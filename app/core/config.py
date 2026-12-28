"""Application configuration and AI provider settings.

Secrets are never hard-coded.  Values are resolved in this order:

1. Environment variables (highest priority) - see ``.env.example``.
2. Local user configuration file ``<AAD_HOME>/config.json`` (created by the
   Settings dialog, stored with owner-only permissions on POSIX).
3. Built-in defaults.

``.env`` files in the current directory or repository root are loaded into the
process environment (without overriding variables that are already set).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from app.core.util import atomic_write_json, read_json

APP_DIR_NAME = ".ai_audio_director"
REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"


def load_dotenv(path: Path | str) -> dict[str, str]:
    """Minimal .env parser (KEY=VALUE, optional quotes, ``#`` comments)."""
    loaded: dict[str, str] = {}
    path = Path(path)
    if not path.is_file():
        return loaded
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return loaded
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
        loaded[key] = value
    return loaded


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return default if value is None else value.strip()


def _env_any(name: str, current: str) -> str:
    """Return env value when the variable is set (even to empty), else current."""
    if name in os.environ:
        return os.environ[name].strip()
    return current


def _env_bool(name: str, default: Any) -> bool:
    """Boolean from environment (1/true/yes/on) when set, else from *default*."""
    if name in os.environ:
        return os.environ[name].strip().lower() in ("1", "true", "yes", "on")
    if isinstance(default, bool):
        return default
    return str(default).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class ProviderSettings:
    provider: str = "none"  # none | openai_compatible | faster_whisper
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    timeout: float = 90.0

    def is_available(self) -> bool:
        if self.provider == "openai_compatible":
            return bool(self.base_url and self.model)
        if self.provider == "faster_whisper":
            return True
        return False

    def identity(self) -> str:
        """Provider identity *without* secrets - safe to use in cache keys/logs."""
        return f"{self.provider}|{self.base_url}|{self.model}"

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.model,
            "available": self.is_available(),
        }


@dataclass
class AppConfig:
    home_dir: Path = field(default_factory=lambda: Path.home() / APP_DIR_NAME)
    cache_dir: Optional[Path] = None
    library_db: Optional[Path] = None
    projects_dir: Optional[Path] = None
    log_dir: Optional[Path] = None
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    vision: ProviderSettings = field(default_factory=ProviderSettings)
    llm: ProviderSettings = field(default_factory=ProviderSettings)
    stt: ProviderSettings = field(default_factory=ProviderSettings)
    whisper_model: str = "small"
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    update_repo: str = ""              # GitHub repo for in-app updates: "owner/AI-AUDIO-DIRECTOR"
    auto_check_updates: bool = True    # check GitHub Releases when the app starts
    synth_sfx: bool = True             # synthesise SFX by code when the SFX library has no matching asset
    recent_projects: list[str] = field(default_factory=list)  # recently opened/saved .aadproj paths (start page)
    config_file: Optional[Path] = None

    def __post_init__(self) -> None:
        self.home_dir = Path(self.home_dir).expanduser()
        if self.cache_dir is None:
            self.cache_dir = self.home_dir / "cache"
        if self.library_db is None:
            self.library_db = self.home_dir / "library.sqlite"
        if self.projects_dir is None:
            self.projects_dir = self.home_dir / "projects"
        if self.log_dir is None:
            self.log_dir = self.home_dir / "logs"
        if self.config_file is None:
            self.config_file = self.home_dir / "config.json"
        self.cache_dir = Path(self.cache_dir)
        self.library_db = Path(self.library_db)
        self.projects_dir = Path(self.projects_dir)
        self.log_dir = Path(self.log_dir)
        self.config_file = Path(self.config_file)

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, load_dotenv_files: bool = True) -> "AppConfig":
        if load_dotenv_files:
            load_dotenv(Path.cwd() / ".env")
            load_dotenv(REPO_ROOT / ".env")

        home = Path(_env("AAD_HOME", str(Path.home() / APP_DIR_NAME))).expanduser()
        config_file = home / "config.json"
        local: dict[str, Any] = read_json(config_file, default={}) or {}

        cfg = cls(
            home_dir=home,
            cache_dir=home / "cache",
            library_db=home / "library.sqlite",
            projects_dir=home / "projects",
            log_dir=home / "logs",
            config_file=config_file,
        )
        cfg.ffmpeg = _env("AAD_FFMPEG", str(local.get("ffmpeg", "ffmpeg")))
        cfg.ffprobe = _env("AAD_FFPROBE", str(local.get("ffprobe", "ffprobe")))
        cfg.whisper_model = _env("AAD_WHISPER_MODEL", str(local.get("whisper_model", "small")))
        cfg.whisper_device = _env("AAD_WHISPER_DEVICE", str(local.get("whisper_device", "auto")))
        cfg.whisper_compute_type = _env(
            "AAD_WHISPER_COMPUTE_TYPE", str(local.get("whisper_compute_type", "int8"))
        )
        cfg.update_repo = _env("AAD_UPDATE_REPO", str(local.get("update_repo", "") or "")).strip()
        cfg.auto_check_updates = _env_bool("AAD_AUTO_CHECK_UPDATES", local.get("auto_check_updates", True))
        cfg.synth_sfx = _env_bool("AAD_SYNTH_SFX", local.get("synth_sfx", True))
        raw_recent = local.get("recent_projects")
        if isinstance(raw_recent, (list, tuple)):
            cfg.recent_projects = [str(p) for p in raw_recent if str(p).strip()]
        else:  # missing or corrupt value should never block start-up
            cfg.recent_projects = []
        if _env("AAD_LIBRARY_DB"):
            cfg.library_db = Path(_env("AAD_LIBRARY_DB")).expanduser()

        cfg.vision = cls._load_provider(local.get("vision", {}), "VISION")
        cfg.llm = cls._load_provider(local.get("llm", {}), "LLM")
        cfg.stt = cls._load_provider(local.get("stt", {}), "STT")

        # Default model names for OpenAI-compatible Whisper transcription
        if cfg.stt.provider == "openai_compatible":
            if not cfg.stt.base_url:
                cfg.stt.base_url = _env("AAD_STT_BASE_URL", DEFAULT_OPENAI_BASE_URL)
            if not cfg.stt.model:
                cfg.stt.model = "whisper-1"
        return cfg

    @staticmethod
    def _load_provider(local: dict[str, Any], prefix: str) -> ProviderSettings:
        provider = _env_any(f"AAD_{prefix}_PROVIDER", str(local.get("provider", "none") or "none")).lower()
        base_url = _env_any(f"AAD_{prefix}_BASE_URL", str(local.get("base_url", "") or ""))
        model = _env_any(f"AAD_{prefix}_MODEL", str(local.get("model", "") or ""))
        api_key = _env_any(f"AAD_{prefix}_API_KEY", str(local.get("api_key", "") or ""))
        if provider == "openai_compatible" and not base_url:
            base_url = DEFAULT_OPENAI_BASE_URL
        timeout = float(local.get("timeout", 90.0) or 90.0)
        return ProviderSettings(provider=provider, base_url=base_url, model=model, api_key=api_key, timeout=timeout)

    # ------------------------------------------------------------------ save
    def ensure_dirs(self) -> None:
        for d in (self.home_dir, self.cache_dir, self.projects_dir, self.log_dir):
            Path(d).mkdir(parents=True, exist_ok=True)
        Path(self.library_db).parent.mkdir(parents=True, exist_ok=True)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ffmpeg": self.ffmpeg,
            "ffprobe": self.ffprobe,
            "whisper_model": self.whisper_model,
            "whisper_device": self.whisper_device,
            "whisper_compute_type": self.whisper_compute_type,
            "update_repo": self.update_repo,
            "auto_check_updates": bool(self.auto_check_updates),
            "synth_sfx": bool(self.synth_sfx),
            "recent_projects": list(self.recent_projects or []),
            "vision": {
                "provider": self.vision.provider,
                "base_url": self.vision.base_url,
                "model": self.vision.model,
                "api_key": self.vision.api_key,
                "timeout": self.vision.timeout,
            },
            "llm": {
                "provider": self.llm.provider,
                "base_url": self.llm.base_url,
                "model": self.llm.model,
                "api_key": self.llm.api_key,
                "timeout": self.llm.timeout,
            },
            "stt": {
                "provider": self.stt.provider,
                "base_url": self.stt.base_url,
                "model": self.stt.model,
                "api_key": self.stt.api_key,
                "timeout": self.stt.timeout,
            },
        }

    def save_local(self) -> Path:
        """Persist provider settings to the local (non-repository) config file."""
        self.ensure_dirs()
        target = Path(self.config_file) if self.config_file else Path(self.home_dir) / "config.json"
        atomic_write_json(target, self.as_dict())
        try:
            os.chmod(target, 0o600)  # owner-only on POSIX; harmless attempt on Windows
        except OSError:  # pragma: no cover
            pass
        return target

    # --------------------------------------------------------------- reports
    def status_lines(self) -> list[str]:
        lines = []
        for label, prov in (("Vision", self.vision), ("Language model", self.llm), ("Speech-to-text", self.stt)):
            state = "configured" if prov.is_available() else "not configured"
            model = prov.model or "-"
            lines.append(f"{label}: {prov.provider} ({model}) - {state}")
        return lines


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 4:
        return "*" * len(value)
    return "*" * (len(value) - 4) + value[-4:]
