"""Loads sound-design, mastering and voice presets from ``assets/presets``."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from app.core.models import MasteringSettings, VoiceSettings

DEFAULT_PRESETS_DIR = Path(__file__).resolve().parents[2] / "assets" / "presets"


def presets_dir() -> Path:
    override = os.environ.get("AAD_PRESETS_DIR")
    return Path(override).expanduser() if override else DEFAULT_PRESETS_DIR


def _read(name: str) -> dict[str, Any]:
    path = presets_dir() / name
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_sound_design_presets() -> list[dict[str, Any]]:
    return copy.deepcopy(_read("sound_design_presets.json").get("presets", []))


def design_preset_ids() -> list[str]:
    return [p["id"] for p in load_sound_design_presets()]


def design_preset_names() -> list[tuple[str, str]]:
    return [(p["id"], p["name"]) for p in load_sound_design_presets()]


def get_design_preset(preset_id: str | None) -> dict[str, Any]:
    presets = load_sound_design_presets()
    for preset in presets:
        if preset["id"] == preset_id:
            return preset
    return presets[0]


def load_mastering_presets() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(_read("mastering_presets.json").get("presets", {}))


def get_mastering_preset(preset_id: str | None) -> dict[str, Any]:
    presets = load_mastering_presets()
    if preset_id and preset_id in presets:
        return presets[preset_id]
    return presets.get("youtube") or next(iter(presets.values()))


def mastering_settings_from_preset(preset_id: str | None) -> MasteringSettings:
    data = get_mastering_preset(preset_id)
    return MasteringSettings(
        preset=str(preset_id if preset_id in load_mastering_presets() else "youtube"),
        target_lufs=float(data.get("target_lufs", -14.0)),
        true_peak_db=float(data.get("true_peak_db", -1.0)),
        sample_rate=int(data.get("sample_rate", 48000)),
        bit_depth=int(data.get("bit_depth", 24)),
        highpass_hz=float(data.get("highpass_hz", 25.0)),
        limiter=bool(data.get("limiter", True)),
    )


def load_voice_presets() -> dict[str, dict[str, Any]]:
    return copy.deepcopy(_read("voice_presets.json").get("profiles", {}))


def voice_settings_from_profile(profile_id: str | None, enabled: bool = True) -> VoiceSettings:
    profiles = load_voice_presets()
    profile_key = profile_id if profile_id in profiles else "clean"
    data = profiles.get(profile_key, {})
    is_enabled = bool(enabled and data.get("enabled", True) and profile_key != "none")
    if profile_key == "none":
        profile_key = "clean"
    return VoiceSettings(
        enabled=is_enabled,
        profile=profile_key,
        denoise=bool(data.get("denoise", True)),
        denoise_strength=float(data.get("denoise_strength", 0.5)),
        hum_removal=bool(data.get("hum_removal", True)),
        hum_freq=0.0,
        eq=bool(data.get("eq", True)),
        presence_db=float(data.get("presence_db", 2.0)),
        lowmid_cut_db=float(data.get("lowmid_cut_db", -1.5)),
        compressor=bool(data.get("compressor", True)),
        comp_ratio=float(data.get("comp_ratio", 2.5)),
        comp_threshold_db=float(data.get("comp_threshold_db", -18.0)),
        deess=bool(data.get("deess", True)),
        deess_strength=float(data.get("deess_strength", 0.5)),
        normalize_lufs=data.get("normalize_lufs", -16.0),
        highpass_hz=float(data.get("highpass_hz", 80.0)),
    )
