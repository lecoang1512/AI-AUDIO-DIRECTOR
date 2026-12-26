"""In-app update support based on GitHub Releases.

The desktop app compares its own version (:data:`app.version.__version__`) with the
latest release of the configured GitHub repository (``owner/AI-AUDIO-DIRECTOR``).

* Source installation (``python -m app.main`` inside the project folder): the
  release asset ``AI-AUDIO-DIRECTOR-v<X.Y.Z>-source.zip`` (produced by the
  *Release* GitHub Actions workflow) is downloaded, validated and copied over the
  project folder, then the app restarts.  User data (``~/.ai_audio_director``),
  ``.venv``, ``.env`` and any media/exports are never touched.
* Packaged build (PyInstaller, ``sys.frozen``): the UI only opens the release page
  so the user downloads the installer for their operating system.

Everything here is Qt-free and unit-tested headless.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app.version import __version__

GITHUB_API = "https://api.github.com"
PLACEHOLDER_OWNER = "your-username"
SOURCE_ASSET_PREFIX = "AI-AUDIO-DIRECTOR-"
SOURCE_ASSET_SUFFIX = "-source.zip"
USER_AGENT = f"AI-Audio-Director/{__version__}"


class UpdateError(RuntimeError):
    """Raised when checking for or applying an update fails."""


# --------------------------------------------------------------------- versions
def parse_version(text: str) -> tuple[int, ...]:
    """``'v0.3.0'`` → ``(0, 3, 0)``; non-numeric suffixes are ignored."""
    match = re.search(r"(\d+(?:\.\d+)*)", str(text or ""))
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def is_newer(candidate: str, current: str = __version__) -> bool:
    cand, cur = parse_version(candidate), parse_version(current)
    if not cand or not cur:
        return False
    width = max(len(cand), len(cur))
    cand = cand + (0,) * (width - len(cand))
    cur = cur + (0,) * (width - len(cur))
    return cand > cur


# ------------------------------------------------------------------------- repo
def normalize_repo(repo: str) -> str:
    """Accept ``owner/name``, a GitHub URL or ``git@github.com:owner/name.git``."""
    text = str(repo or "").strip()
    text = re.sub(r"^git@github\.com:", "", text, flags=re.I)
    text = re.sub(r"^https?://(www\.)?github\.com/", "", text, flags=re.I)
    text = text.strip("/")
    if text.endswith(".git"):
        text = text[:-4]
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", text):
        return text
    return ""


def is_repo_configured(repo: str) -> bool:
    normalized = normalize_repo(repo)
    if not normalized:
        return False
    owner = normalized.split("/", 1)[0].lower()
    return owner not in ("", PLACEHOLDER_OWNER, "owner", "username")


# ---------------------------------------------------------------------- release
@dataclass
class ReleaseInfo:
    tag: str = ""
    version: str = ""
    name: str = ""
    notes: str = ""
    html_url: str = ""
    published_at: str = ""
    assets: list[dict] = field(default_factory=list)

    def source_zip_url(self) -> Optional[str]:
        for asset in self.assets:
            name = str(asset.get("name") or "")
            url = asset.get("browser_download_url")
            if url and name.startswith(SOURCE_ASSET_PREFIX) and name.endswith(SOURCE_ASSET_SUFFIX):
                return str(url)
        return None


def _request(url: str, timeout: float = 15.0, accept: Optional[str] = None) -> urllib.request.Request:
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    return urllib.request.Request(url, headers=headers)


def _http_get_json(url: str, timeout: float = 15.0) -> dict:
    try:
        with urllib.request.urlopen(_request(url, timeout, "application/vnd.github+json"), timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("Repo hoặc Release chưa tồn tại trên GitHub (404).") from exc
        if exc.code in (403, 429):
            raise UpdateError("GitHub đang giới hạn truy cập (rate limit) — thử lại sau ít phút.") from exc
        raise UpdateError(f"GitHub trả về lỗi HTTP {exc.code}.") from exc
    except Exception as exc:  # noqa: BLE001 - any network error
        raise UpdateError(f"Không truy cập được GitHub: {exc}") from exc


def fetch_latest_release(repo: str, timeout: float = 15.0) -> ReleaseInfo:
    normalized = normalize_repo(repo)
    if not normalized:
        raise UpdateError("Chưa cấu hình GitHub repo (dạng owner/AI-AUDIO-DIRECTOR).")
    data = _http_get_json(f"{GITHUB_API}/repos/{normalized}/releases/latest", timeout=timeout)
    tag = str(data.get("tag_name") or data.get("name") or "")
    return ReleaseInfo(
        tag=tag,
        version=tag.lstrip("vV") if tag else "",
        name=str(data.get("name") or tag),
        notes=str(data.get("body") or ""),
        html_url=str(data.get("html_url") or f"https://github.com/{normalized}/releases"),
        published_at=str(data.get("published_at") or ""),
        assets=list(data.get("assets") or []),
    )


def check_for_update(repo: str, current: str = __version__, timeout: float = 15.0) -> Optional[ReleaseInfo]:
    """Return the latest release when it is newer than *current*, else None."""
    release = fetch_latest_release(repo, timeout=timeout)
    if release.version and is_newer(release.version, current):
        return release
    return None


# ------------------------------------------------------------ download / apply
def download_file(url: str, dest: Path | str, timeout: float = 120.0) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(_request(url, timeout), timeout=timeout) as resp, open(dest, "wb") as fh:
            shutil.copyfileobj(resp, fh)
    except Exception as exc:  # noqa: BLE001 - any network error
        raise UpdateError(f"Tải bản cập nhật thất bại: {exc}") from exc
    if dest.stat().st_size == 0:
        raise UpdateError("Tệp cập nhật tải về bị rỗng.")
    return dest


def _safe_parts(info: zipfile.ZipInfo) -> list[str]:
    name = info.filename.replace("\\", "/")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or ":" in parts[0]:
        raise UpdateError(f"Đường dẫn không an toàn trong gói cập nhật: {info.filename}")
    return parts


def apply_source_zip(zip_path: Path | str, app_root: Path | str) -> int:
    """Copy the files of a source release zip over *app_root*; returns files written.

    * A single top-level folder (``AI-AUDIO-DIRECTOR/…``, as created by
      ``git archive``) is stripped.
    * Paths escaping *app_root* are rejected (zip-slip protection).
    * ``.git``, ``.venv`` and ``.env`` / ``.env.*`` (except ``.env.example``) are
      never overwritten.
    """
    app_root = Path(app_root).resolve()
    if not (app_root / "app").is_dir():
        raise UpdateError(f"Thư mục ứng dụng không hợp lệ: {app_root}")
    try:
        archive = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise UpdateError("Gói cập nhật không phải file zip hợp lệ.") from exc
    with archive:
        entries = [(info, _safe_parts(info)) for info in archive.infolist() if not info.is_dir()]
        if not entries:
            raise UpdateError("Gói cập nhật rỗng.")
        first_parts = {parts[0] for _, parts in entries}
        strip_prefix = len(first_parts) == 1 and all(len(parts) > 1 for _, parts in entries)
        written = 0
        for info, parts in entries:
            rel = parts[1:] if strip_prefix else parts
            target = app_root.joinpath(*rel).resolve()
            if app_root not in target.parents:
                raise UpdateError(f"Đường dẫn không an toàn trong gói cập nhật: {info.filename}")
            head = rel[0]
            if head in (".git", ".venv") or (head.startswith(".env") and head != ".env.example"):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            written += 1
        return written


def pip_install_requirements(app_root: Path | str, timeout: float = 300.0) -> bool:
    """Best-effort ``pip install -r requirements.txt`` using the running interpreter."""
    requirements = Path(app_root) / "requirements.txt"
    if not requirements.is_file():
        return True
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(requirements)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout,
        )
        return result.returncode == 0
    except Exception:  # noqa: BLE001 - offline / timeout → caller shows a warning
        return False


def download_and_apply_update(release: ReleaseInfo, app_root: Path | str, timeout: float = 120.0) -> dict:
    """Download the source asset of *release*, copy it over *app_root*, refresh deps."""
    url = release.source_zip_url()
    if not url:
        raise UpdateError("Bản phát hành trên GitHub không có gói nguồn (AI-AUDIO-DIRECTOR-v…-source.zip).")
    with tempfile.TemporaryDirectory(prefix="aad_update_") as tmp:
        zip_path = Path(tmp) / "update.zip"
        download_file(url, zip_path, timeout=timeout)
        written = apply_source_zip(zip_path, app_root)
    deps_ok = pip_install_requirements(app_root)
    return {"version": release.version, "files_written": written, "dependencies_ok": deps_ok}


# ------------------------------------------------------------------- runtime
def app_root_dir() -> Path:
    """Project folder that contains the ``app`` package (source installations)."""
    import app as app_package

    return Path(app_package.__file__).resolve().parent.parent


def is_frozen() -> bool:
    """True inside a PyInstaller executable / .app bundle."""
    return bool(getattr(sys, "frozen", False))
