"""Audio/video I/O helpers built on FFmpeg + the standard library ``wave`` module.

FFmpeg is the only external runtime dependency for the audio pipeline.  WAV
writing (16/24/32-bit PCM) is implemented here so exported stems do not require
any extra Python package.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Optional

import numpy as np

AUDIO_EXTENSIONS = {".wav", ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".aiff", ".aif", ".wma", ".mka"}


class AudioIOError(RuntimeError):
    pass


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:  # ffmpeg missing
        raise AudioIOError(f"Executable not found: {cmd[0]}. Install FFmpeg and/or check AAD_FFMPEG / AAD_FFPROBE.") from exc


def ffmpeg_available(ffmpeg: str = "ffmpeg") -> bool:
    path = shutil.which(ffmpeg) if not Path(ffmpeg).is_file() else ffmpeg
    if not path:
        return False
    try:
        res = subprocess.run([ffmpeg, "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        return res.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def ffmpeg_version(ffmpeg: str = "ffmpeg") -> str:
    try:
        res = subprocess.run([ffmpeg, "-version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        first = res.stdout.decode("utf-8", "replace").splitlines()[0] if res.stdout else ""
        return first.strip()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Probing
# ---------------------------------------------------------------------------

def probe_media(path: Path | str, ffprobe: str = "ffprobe") -> dict:
    """Return raw ffprobe JSON (format + streams) for a media file."""
    path = Path(path)
    if not path.is_file():
        raise AudioIOError(f"Media file not found: {path}")
    cmd = [
        ffprobe, "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    res = _run(cmd)
    if res.returncode != 0:
        message = res.stderr.decode("utf-8", "replace").strip()
        raise AudioIOError(f"ffprobe failed for {path.name}: {message}")
    try:
        return json.loads(res.stdout.decode("utf-8", "replace") or "{}")
    except ValueError as exc:
        raise AudioIOError(f"ffprobe returned invalid JSON for {path.name}") from exc


def probe_audio(path: Path | str, ffprobe: str = "ffprobe") -> dict:
    """Return basic audio metadata: duration, sample_rate, channels, codec, bit_rate."""
    data = probe_media(path, ffprobe)
    streams = data.get("streams", [])
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise AudioIOError(f"No audio stream found in {Path(path).name}")
    fmt = data.get("format", {})
    duration = 0.0
    for candidate in (audio.get("duration"), fmt.get("duration")):
        try:
            duration = float(candidate)
            break
        except (TypeError, ValueError):
            continue
    bit_rate = 0
    for candidate in (audio.get("bit_rate"), fmt.get("bit_rate")):
        try:
            bit_rate = int(float(candidate))
            break
        except (TypeError, ValueError):
            continue
    return {
        "duration": duration,
        "sample_rate": int(audio.get("sample_rate", 0) or 0),
        "channels": int(audio.get("channels", 0) or 0),
        "codec": str(audio.get("codec_name", "")),
        "bit_rate": bit_rate,
        "bits_per_sample": int(audio.get("bits_per_sample", 0) or 0),
        "sample_fmt": str(audio.get("sample_fmt", "")),
    }


# ---------------------------------------------------------------------------
# Decoding
# ---------------------------------------------------------------------------

def decode_audio(
    path: Path | str,
    sr: int = 48000,
    channels: int = 2,
    ffmpeg: str = "ffmpeg",
    start: Optional[float] = None,
    duration: Optional[float] = None,
) -> np.ndarray:
    """Decode any media file to float32 PCM of shape (samples, channels)."""
    path = Path(path)
    if not path.is_file():
        raise AudioIOError(f"Audio source not found: {path}")
    cmd = [ffmpeg, "-v", "error", "-nostdin"]
    if start is not None and start > 0:
        cmd += ["-ss", f"{float(start):.6f}"]
    cmd += ["-i", str(path)]
    if duration is not None and duration > 0:
        cmd += ["-t", f"{float(duration):.6f}"]
    cmd += [
        "-vn", "-sn", "-dn", "-map", "0:a:0",
        "-ac", str(int(channels)), "-ar", str(int(sr)),
        "-f", "f32le", "-acodec", "pcm_f32le", "-",
    ]
    res = _run(cmd)
    if res.returncode != 0:
        message = res.stderr.decode("utf-8", "replace").strip()
        raise AudioIOError(f"FFmpeg could not decode audio from {path.name}: {message}")
    raw = np.frombuffer(res.stdout, dtype="<f4")
    usable = (raw.size // channels) * channels
    if usable == 0:
        raise AudioIOError(f"No audio samples decoded from {path.name}")
    return raw[:usable].reshape(-1, channels).astype(np.float32).copy()


def extract_audio_for_stt(video_path: Path | str, out_wav: Path | str, ffmpeg: str = "ffmpeg") -> Path:
    """Extract mono 16 kHz PCM WAV suitable for speech recognition."""
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-v", "error", "-nostdin", "-i", str(video_path),
        "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav),
    ]
    res = _run(cmd)
    if res.returncode != 0:
        raise AudioIOError(res.stderr.decode("utf-8", "replace").strip() or "audio extraction failed")
    return out_wav


# ---------------------------------------------------------------------------
# WAV writing / reading (PCM 16/24/32-bit integer)
# ---------------------------------------------------------------------------

def write_wav(path: Path | str, signal: np.ndarray, sr: int, bit_depth: int = 24) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    x = np.asarray(signal, dtype=np.float32)
    if x.ndim == 1:
        x = x[:, None]
    n, ch = x.shape
    width = {16: 2, 24: 3, 32: 4}.get(int(bit_depth))
    if width is None:
        raise ValueError(f"Unsupported bit depth: {bit_depth}")
    clipped = np.clip(x, -1.0, 1.0)
    if bit_depth == 16:
        data = np.round(clipped * 32767.0).astype("<i2").tobytes()
    elif bit_depth == 24:
        i32 = np.round(clipped.astype(np.float64) * 8388607.0).astype("<i4")
        b = np.ascontiguousarray(i32).view(np.uint8).reshape(-1, 4)[:, :3]
        data = np.ascontiguousarray(b).tobytes()
    else:
        data = np.round(clipped.astype(np.float64) * 2147483647.0).astype("<i4").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(int(sr))
        w.writeframes(data)
    return path


def read_wav(path: Path | str) -> tuple[np.ndarray, int, int]:
    """Read a PCM WAV written by :func:`write_wav` (or any PCM 16/24/32-bit WAV)."""
    with wave.open(str(path), "rb") as w:
        ch = w.getnchannels()
        width = w.getsampwidth()
        sr = w.getframerate()
        frames = w.getnframes()
        raw = w.readframes(frames)
    if width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        i32 = np.zeros((len(b), 4), dtype=np.uint8)
        i32[:, :3] = b
        # sign extend
        neg = (b[:, 2] & 0x80) != 0
        i32[neg, 3] = 0xFF
        data = i32.view("<i4").ravel().astype(np.float32) / 8388608.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise AudioIOError(f"Unsupported WAV sample width: {width} bytes")
    usable = (len(data) // ch) * ch
    return data[:usable].reshape(-1, ch), sr, ch


def wav_info(path: Path | str) -> dict:
    with wave.open(str(path), "rb") as w:
        return {
            "channels": w.getnchannels(),
            "sample_width": w.getsampwidth(),
            "sample_rate": w.getframerate(),
            "frames": w.getnframes(),
            "duration": w.getnframes() / float(w.getframerate() or 1),
        }


# ---------------------------------------------------------------------------
# Extracting a video's audio track for the in-app preview player
# ---------------------------------------------------------------------------

def extract_audio_wav(
    video_path: Path | str,
    out_path: Path | str,
    ffmpeg: str = "ffmpeg",
    sample_rate: int = 48000,
    channels: int = 2,
) -> bool:
    """Extract the audio stream of *video_path* to a 16-bit PCM WAV file.

    Returns True on success.  Used by the desktop preview player so that it only
    ever plays a plain WAV (no video decoding through Qt Multimedia).
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-v", "error", "-nostdin", "-i", str(video_path),
        "-vn", "-ac", str(int(channels)), "-ar", str(int(sample_rate)),
        "-c:a", "pcm_s16le", str(out_path),
    ]
    res = _run(cmd)
    return res.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 44


# ---------------------------------------------------------------------------
# Muxing preview video (video stream + rendered mix)
# ---------------------------------------------------------------------------

def mux_video_audio(
    video_path: Path | str,
    audio_path: Path | str,
    out_path: Path | str,
    ffmpeg: str = "ffmpeg",
    duration: Optional[float] = None,
) -> bool:
    """Create an MP4 preview with the original video stream and new audio.

    Tries stream copy first; falls back to a fast H.264 re-encode.  Returns True
    on success, False when FFmpeg cannot produce the file.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base = [ffmpeg, "-y", "-v", "error", "-nostdin", "-i", str(video_path), "-i", str(audio_path), "-map", "0:v:0", "-map", "1:a:0"]
    tail = ["-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    if duration:
        tail += ["-t", f"{float(duration):.3f}"]
    attempts = [["-c:v", "copy"] + tail, ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"] + tail]
    for extra in attempts:
        res = _run(base + extra + [str(out_path)])
        if res.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
            return True
    return False
