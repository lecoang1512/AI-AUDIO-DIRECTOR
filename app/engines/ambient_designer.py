"""AI Ambient Sound Designer.

Maps each scene's environment to ambience keywords, finds matching loops in the
user's ambient library and lays them on A5 for the whole scene with equal-power
crossfades (so adjacent environments crossfade naturally), looping seamlessly
with crossfades.  Levels are set from the preset and further lowered under
dialogue by the mixer's ducking bus so ambience never masks speech.
"""

from __future__ import annotations

from typing import Optional

from app.audio.library import AudioLibrary, SearchHit
from app.core.models import (
    STATUS_APPROVED,
    STATUS_PROPOSED,
    SOURCE_KIND_ASSET,
    AnalysisResult,
    AudioClip,
)
from app.core.labels_vi import env_vi
from app.core.util import clamp

ENV_QUERIES: dict[str, list[str]] = {
    "forest": ["forest", "birds", "wind", "leaves", "nature"],
    "nature": ["nature", "forest", "birds", "wind"],
    "beach": ["beach", "waves", "ocean", "sea", "wind"],
    "city": ["city", "traffic", "urban", "street", "crowd"],
    "office": ["office", "room tone", "keyboard", "computer"],
    "restaurant": ["restaurant", "crowd", "dishes", "kitchen"],
    "factory": ["factory", "machinery", "industrial", "machine"],
    "rain": ["rain", "rainfall", "thunder", "storm"],
    "night": ["night", "crickets", "owl"],
    "indoor": ["room tone", "indoor", "interior", "ambience"],
    "outdoor": ["wind", "outdoor", "ambience"],
    "unknown": [],
}


def _window(scene, range_: Optional[tuple[float, float]]) -> Optional[tuple[float, float]]:
    if range_ is None:
        return scene.start, scene.end
    a = max(scene.start, float(range_[0]))
    b = min(scene.end, float(range_[1]))
    return (a, b) if (b - a) >= 0.5 else None


def plan_ambient(
    analysis: AnalysisResult,
    preset: dict,
    library: AudioLibrary,
    timeline_duration: float,
    variant: int = 0,
    range_: Optional[tuple[float, float]] = None,
    exclude_assets: Optional[set[str]] = None,
    mode: str = "auto",
) -> tuple[list[AudioClip], list[str]]:
    clips: list[AudioClip] = []
    notes: list[str] = []
    if not analysis or not analysis.scenes:
        return clips, notes
    if not preset.get("ambient_enabled", True) or float(preset.get("ambient_intensity", 0.0)) <= 0:
        return clips, notes

    intensity = float(preset.get("ambient_intensity", 0.3))
    status = STATUS_APPROVED if mode == "auto" else STATUS_PROPOSED
    exclude = set(exclude_assets or set())
    used: set[str] = set()
    missing_envs: set[str] = set()
    no_library_note = False

    for scene in analysis.scenes:
        window = _window(scene, range_)
        if window is None:
            continue
        w0, w1 = window
        wlen = w1 - w0
        environment = (scene.environment or "unknown").strip().lower()
        queries = ENV_QUERIES.get(environment, [])
        if not queries:
            if environment not in missing_envs:
                missing_envs.add(environment)
                notes.append(f"Cảnh {scene.index + 1}: bối cảnh '{env_vi(environment)}' chưa có âm thanh môi trường tương ứng — không thêm ambience.")
            continue

        hits = library.search(kind="ambient", query=" ".join(queries), limit=10)
        if not hits:
            hits = library.search(kind="ambient", query="ambience", limit=10)
        if exclude:
            filtered = [h for h in hits if h.asset.id not in exclude]
            if filtered:
                hits = filtered
        if not hits:
            if not no_library_note:
                no_library_note = True
                notes.append("Thư viện chưa có âm thanh môi trường (ambient) — hãy nhập file ambience để bật tiếng nền.")
            continue

        def rank(hit: SearchHit) -> tuple:
            unused = 1 if hit.asset.id in used else 0
            loop_bonus = 0.4 if hit.asset.loopable else 0.0
            long_bonus = 0.3 if hit.asset.duration >= wlen else 0.0
            return (unused, -(hit.score + loop_bonus + long_bonus), hit.asset.name.lower())

        ranked = sorted(hits, key=rank)
        asset = ranked[int(variant) % min(len(ranked), 4)].asset if variant else ranked[0].asset
        used.add(asset.id)

        gain = clamp(-24.0 + 12.0 * intensity, -30.0, -10.0)
        fade = min(0.9, wlen * 0.25)
        loop_xfade = min(0.8, float(asset.duration or 1.0) * 0.25) if float(asset.duration or 0.0) > 2.0 else 0.15
        clip = AudioClip(
            track="A5", asset_id=asset.id, source_path=asset.path, name=asset.name,
            start=round(w0, 3), duration=round(wlen, 3), gain_db=round(float(gain), 1),
            fade_in=round(fade, 3), fade_out=round(fade, 3), fade_curve="equal_power",
            loop=True, loop_crossfade=round(loop_xfade, 2), intensity=round(intensity, 2),
            reason=f"Âm thanh môi trường cho cảnh {scene.index + 1}: '{env_vi(environment)}' → vòng lặp '{asset.name}'.",
            role="ambient", source_kind=SOURCE_KIND_ASSET, status=status,
        )
        clips.append(clip)
    return clips, notes
