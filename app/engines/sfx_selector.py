"""AI Sound Effect Designer.

Spots sound-effect moments from several sources, in priority order:

* AI vision ``sfx_moments`` per scene (action / object driven suggestions),
* LLM ``sfx_hints`` from the emotional-arc pass,
* scene transitions (whoosh / swipe),
* visual motion peaks (only for higher-density presets),
* comedic accents for funny scenes,
* cinematic risers + impacts on key moments (A6, when the preset enables it).

Candidates are budgeted by ``max_sfx_per_minute``, de-duplicated in time and
matched against the user's SFX library through lexical-semantic search.  If no
suitable asset exists and synthesis is allowed (``allow_synth``), the SFX is
**synthesised by code from the context** — category + keywords + intensity + time
pick a recipe and a deterministic seed (``app.audio.sfx_synth``), so SFX never
depend on what is in the library.  Nothing is downloaded and no copyrighted
material is used.  When synthesis is disabled the candidate is skipped as before.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.audio import sfx_synth, taxonomy
from app.audio.library import AudioLibrary
from app.core.models import (
    STATUS_APPROVED,
    STATUS_PROPOSED,
    SOURCE_KIND_ASSET,
    SOURCE_KIND_SYNTH,
    AnalysisResult,
    AudioClip,
)
from app.core.labels_vi import env_vi, moment_type_vi
from app.core.util import clamp

logger = logging.getLogger(__name__)

CATEGORY_QUERIES: dict[str, list[str]] = {
    "transitions": ["whoosh", "swipe", "transition"],
    "impacts": ["impact", "boom", "hit"],
    "ui": ["pop", "click", "notification"],
    "real_world": ["footsteps", "door", "object"],
    "emotional": ["suspense", "accent", "surprise"],
}

_CATEGORY_MAP = {
    "transition": "transitions", "transitions": "transitions", "trans": "transitions",
    "riser": "transitions", "reverse": "transitions", "whoosh": "transitions",
    "impact": "impacts", "impacts": "impacts", "hit": "impacts", "boom": "impacts",
    "ui": "ui", "interface": "ui", "notification": "ui", "glitch": "ui",
    "real_world": "real_world", "real world": "real_world", "real-world": "real_world",
    "foley": "real_world", "action": "real_world",
    "emotional": "emotional", "suspense": "emotional", "tension": "emotional", "surprise": "emotional",
}


def map_category(raw: str, keywords: list[str]) -> str:
    key = str(raw or "").strip().lower()
    if key in _CATEGORY_MAP:
        return _CATEGORY_MAP[key]
    inferred = taxonomy.infer_sfx_category(taxonomy.tokenize(" ".join(keywords or []) + " " + key))
    return "" if inferred == "uncategorized" else inferred


def motion_peaks(motion_curve: list[dict], min_value: float = 0.45, min_gap: float = 2.5) -> list[tuple[float, float]]:
    points = sorted(
        ((float(p.get("t", 0.0)), float(p.get("v", 0.0))) for p in (motion_curve or []) if p.get("v", 0) >= min_value),
        key=lambda item: -item[1],
    )
    chosen: list[tuple[float, float]] = []
    for t, v in points:
        if all(abs(t - c[0]) >= min_gap for c in chosen):
            chosen.append((t, v))
    return sorted(chosen)


def _in_range(t: float, range_: Optional[tuple[float, float]]) -> bool:
    if range_ is None:
        return True
    return float(range_[0]) - 0.01 <= t <= float(range_[1]) + 0.01


def _resolve_synth_dir(library: AudioLibrary, override: Optional[Path | str]) -> Path:
    if override:
        return Path(override)
    config = getattr(library, "config", None)
    home = getattr(config, "home_dir", None) if config is not None else None
    db = getattr(library, "db_path", None)
    return sfx_synth.synth_dir_for(home, Path(db).parent if db else None)


def _make_synth_asset(cand: dict[str, Any], category: str, variant: int, synth_dir: Path) -> Optional[dict[str, Any]]:
    """Synthesise a context-matched SFX. Returns id/path/name/duration, or None on failure."""
    keywords = [str(k) for k in (cand.get("keywords") or [])]
    recipe = sfx_synth.choose_recipe(category, keywords)
    try:
        t = float(cand.get("time", 0.0))
        intensity = clamp(float(cand.get("intensity", 0.5)), 0.0, 1.0)
    except (TypeError, ValueError):
        t, intensity = 0.0, 0.5
    base = [category, ",".join(keywords), f"{t:.2f}", int(variant), int(round(intensity * 10)), sfx_synth.SYNTH_VERSION]
    # deterministic variety: some generic transition spots get the faster "swipe" instead of "whoosh"
    if recipe in ("whoosh", "swipe") and "riser" not in " ".join(keywords).lower():
        picker = sfx_synth.seed_for(["variant", recipe] + base)
        if float(np.random.default_rng(picker).random()) < 0.35:
            recipe = "swipe" if recipe == "whoosh" else "whoosh"
    seed = sfx_synth.seed_for([recipe] + base)
    max_duration = None
    if cand.get("end_at") is not None:
        end_at = float(cand["end_at"])
        if end_at < 0.25:
            return None
        max_duration = min(end_at, 3.0)
    try:
        path, duration = sfx_synth.ensure_sfx_file(
            synth_dir, recipe, seed, duration=max_duration, intensity=intensity,
        )
    except Exception:  # noqa: BLE001 - a failed synthesis must never break the design
        logger.warning("Could not synthesise SFX recipe=%s at %.2fs", recipe, t, exc_info=True)
        return None
    label = sfx_synth.RECIPE_LABELS.get(recipe, recipe)
    return {
        "id": f"synth:{recipe}:{seed:08x}",
        "path": str(path),
        "label": label,
        "name": f"{label} (tự tổng hợp)",
        "duration": float(duration),
    }


def plan_sfx(
    analysis: AnalysisResult,
    preset: dict,
    library: AudioLibrary,
    timeline_duration: float,
    variant: int = 0,
    range_: Optional[tuple[float, float]] = None,
    exclude_assets: Optional[set[str]] = None,
    mode: str = "auto",
    allow_synth: bool = True,
    synth_dir: Optional[Path | str] = None,
) -> tuple[list[AudioClip], list[str]]:
    clips: list[AudioClip] = []
    notes: list[str] = []
    if not analysis or not analysis.scenes:
        return clips, notes
    if not preset.get("sfx_enabled", True) or float(preset.get("sfx_density", 0.0)) <= 0:
        return clips, notes

    density = float(preset.get("sfx_density", 0.3))
    cinematic = bool(preset.get("cinematic_enabled", False))
    status = STATUS_APPROVED if mode == "auto" else STATUS_PROPOSED
    exclude = set(exclude_assets or set())
    scenes = analysis.scenes
    candidates: list[dict[str, Any]] = []

    # 1) scene transitions
    for i, scene in enumerate(scenes):
        if i == 0 or not _in_range(scene.start, range_):
            continue
        prev = scenes[i - 1]
        candidates.append({
            "time": scene.start, "category": "transitions", "keywords": ["whoosh", "transition", "swipe"],
            "intensity": clamp(0.35 + 0.5 * float(scene.importance), 0.2, 0.9),
            "reason": f"Chuyển cảnh {i} → {i + 1} ({env_vi(prev.environment)} → {env_vi(scene.environment)}).",
            "score": 0.75 + 0.2 * float(scene.importance), "track": "A4", "lead_frac": 0.35,
        })

    # 2) AI vision suggestions
    for scene in scenes:
        for moment in scene.sfx_moments or []:
            try:
                t = float(moment.get("time", scene.start))
                intensity = clamp(float(moment.get("intensity", 0.6)), 0.1, 1.0)
            except (TypeError, ValueError):
                continue
            if not _in_range(t, range_):
                continue
            keywords = [str(k) for k in (moment.get("keywords") or []) if str(k).strip()]
            cat = map_category(moment.get("category", ""), keywords)
            if not keywords:
                keywords = list(CATEGORY_QUERIES.get(cat, ["accent"]))
            candidates.append({
                "time": t, "category": cat, "keywords": keywords, "intensity": intensity,
                "reason": str(moment.get("reason") or f"Đề xuất từ AI thị giác cho cảnh {scene.index + 1}."),
                "score": 1.0 + 0.3 * intensity, "track": "A4", "lead_frac": 0.25 if cat == "transitions" else 0.0,
            })

    # 3) LLM sfx hints
    for hint in analysis.sfx_hints or []:
        try:
            t = float(hint.get("time", 0.0))
            intensity = clamp(float(hint.get("intensity", 0.6)), 0.1, 1.0)
        except (TypeError, ValueError):
            continue
        if not _in_range(t, range_):
            continue
        keywords = [str(k) for k in (hint.get("keywords") or []) if str(k).strip()]
        cat = map_category(hint.get("category", ""), keywords)
        if not keywords:
            keywords = list(CATEGORY_QUERIES.get(cat, ["accent"]))
        candidates.append({
            "time": t, "category": cat, "keywords": keywords, "intensity": intensity,
            "reason": str(hint.get("reason") or "Đề xuất từ mô hình ngôn ngữ (LLM)."),
            "score": 0.95 + 0.3 * intensity, "track": "A4", "lead_frac": 0.15,
        })

    # 4) visual motion peaks (higher-density presets only)
    if density >= 0.5:
        transitions = [s.start for s in scenes[1:]]
        for t, v in motion_peaks(analysis.motion_curve, min_value=0.45, min_gap=2.5):
            if not _in_range(t, range_):
                continue
            if any(abs(t - cut) < 0.6 for cut in transitions):
                continue
            if v >= 0.7:
                cat, keywords = "impacts", ["impact", "hit"]
            else:
                cat, keywords = "transitions", ["whoosh", "swipe"]
            candidates.append({
                "time": t, "category": cat, "keywords": keywords,
                "intensity": clamp(0.3 + v * 0.5, 0.2, 0.9),
                "reason": f"Chuyển động mạnh tại {t:.1f}s — thêm điểm nhấn âm thanh.",
                "score": 0.45 + 0.3 * v, "track": "A4", "lead_frac": 0.2,
            })

    # 5) comedic accents
    if density >= 0.2:
        for scene in scenes:
            if scene.emotion == "funny" and _in_range(scene.start + 0.2, range_):
                candidates.append({
                    "time": scene.start + 0.2, "category": "ui", "keywords": ["pop", "comedy", "boing"],
                    "intensity": 0.5, "reason": f"Điểm nhấn hài hước cho cảnh {scene.index + 1}.",
                    "score": 0.6, "track": "A4", "lead_frac": 0.0,
                })

    # 6) cinematic layers on key moments (A6)
    if cinematic:
        for moment in analysis.key_moments or []:
            try:
                t = float(moment.get("time", 0.0))
                importance = float(moment.get("importance", 0.5))
            except (TypeError, ValueError):
                continue
            if importance < 0.62 or not _in_range(t, range_):
                continue
            kind = str(moment.get("type", "moment"))
            # Never slam an impact over dialogue: skip opening stings when the first
            # scene already carries speech (the dialogue bus would be masked).
            if kind in ("opening", "ending"):
                scene = next((s for s in scenes if s.start <= t < s.end), None)
                if scene is not None and scene.dialogue_present:
                    continue
            candidates.append({
                "time": t, "category": "impacts", "keywords": ["impact", "boom", "cinematic"],
                "intensity": clamp(0.5 + 0.4 * importance, 0.3, 1.0),
                "reason": f"Impact điện ảnh tại khoảnh khắc '{moment_type_vi(kind)}' ({t:.1f}s).",
                "score": 0.85 + 0.4 * importance, "track": "A6", "lead_frac": 0.0, "layer": True,
            })
            if t >= 1.2:
                candidates.append({
                    "time": t, "end_at": t, "category": "transitions", "keywords": ["riser", "rise", "build"],
                    "intensity": clamp(0.4 + 0.4 * importance, 0.3, 0.9),
                    "reason": f"Riser dẫn vào khoảnh khắc quan trọng tại {t:.1f}s.",
                    "score": 0.7 + 0.3 * importance, "track": "A6", "lead_frac": 0.0, "layer": True,
                })

    # Budget + spacing
    rate = float(preset.get("max_sfx_per_minute", 2.0))
    max_total = max(1, int(math.ceil((timeline_duration / 60.0) * rate)))
    if cinematic:
        max_total = max(max_total, 3)
    min_gap = 0.7

    accepted_starts: list[float] = []
    used_assets: set[str] = set()
    missing_categories: set[str] = set()
    synth_folder = _resolve_synth_dir(library, synth_dir) if allow_synth else None
    synth_count = 0

    for cand in sorted(candidates, key=lambda c: -float(c["score"])):
        if len(accepted_starts) >= max_total:
            break
        category = cand["category"]
        query = " ".join(dict.fromkeys(cand["keywords"]))
        hits = library.search(kind="sfx", query=query, category=category, limit=8) if category else []
        if not hits:
            hits = library.search(kind="sfx", query=query, limit=8)
        if not hits:
            fallback_query = " ".join(CATEGORY_QUERIES.get(category, []))
            if fallback_query:
                hits = library.search(kind="sfx", query=fallback_query, limit=8)
        if hits and exclude:
            filtered = [h for h in hits if h.asset.id not in exclude]
            if filtered:
                hits = filtered
        synth_asset: Optional[dict[str, Any]] = None
        if not hits and synth_folder is not None:
            synth_asset = _make_synth_asset(cand, category, variant, synth_folder)
        if not hits and synth_asset is None:
            if category and category not in missing_categories:
                missing_categories.add(category)
                notes.append(f"Thư viện thiếu âm thanh hiệu ứng nhóm '{category}' — đã bỏ qua một vài đề xuất.")
            continue
        if synth_asset is not None:
            asset_id: Optional[str] = None
            asset_path = str(synth_asset["path"])
            asset_name = str(synth_asset["name"])
            asset_duration = max(0.1, float(synth_asset["duration"]))
        else:
            hits = sorted(hits, key=lambda h: (1 if h.asset.id in used_assets else 0, -h.score, h.asset.name.lower()))
            pick = hits[int(variant) % min(len(hits), 4)] if variant else hits[0]
            asset = pick.asset
            asset_id = asset.id
            asset_path = asset.path
            asset_name = asset.name
            asset_duration = max(0.1, float(asset.duration or 0.0) or 0.5)
        if cand.get("end_at") is not None:
            start = max(0.0, float(cand["end_at"]) - asset_duration)
        else:
            start = max(0.0, float(cand["time"]) - float(cand.get("lead_frac", 0.0)) * asset_duration)
        if start >= timeline_duration - 0.05:
            continue
        if any(abs(start - s) < min_gap for s in accepted_starts):
            continue
        duration = min(asset_duration, timeline_duration - start)
        if duration < 0.08:
            continue
        intensity = float(cand["intensity"])
        layer = bool(cand.get("layer"))
        if layer:
            gain = clamp(-16.0 + 10.0 * density + 4.0 * intensity, -24.0, -2.0)
        else:
            gain = clamp(-20.0 + 12.0 * density + 2.0 * intensity, -26.0, -3.0)
        if category == "impacts":
            fade_in, fade_out = 0.005, min(0.12, duration * 0.4)
        elif category in ("transitions", "emotional"):
            fade_in, fade_out = min(0.06, duration * 0.25), min(0.25, duration * 0.4)
        else:
            fade_in, fade_out = 0.01, min(0.08, duration * 0.35)
        reason = str(cand["reason"])
        if synth_asset is not None:
            reason = f"{reason} · SFX tự tổng hợp bằng code theo ngữ cảnh ({synth_asset.get('label', asset_name)})."
        clip = AudioClip(
            track=cand["track"], asset_id=asset_id, source_path=asset_path, name=asset_name,
            start=round(start, 3), duration=round(duration, 3), gain_db=round(float(gain), 1),
            fade_in=round(fade_in, 3), fade_out=round(fade_out, 3),
            intensity=round(intensity, 2), reason=reason,
            role="cinematic" if layer else "sfx", sfx_category=category,
            source_kind=SOURCE_KIND_SYNTH if synth_asset is not None else SOURCE_KIND_ASSET, status=status,
        )
        clips.append(clip)
        accepted_starts.append(start)
        if synth_asset is not None:
            synth_count += 1
            used_assets.add(str(synth_asset["id"]))
        else:
            used_assets.add(str(asset_id))

    if synth_count:
        notes.append(
            f"Đã tự tổng hợp {synth_count} hiệu ứng âm thanh (SFX) bằng code theo ngữ cảnh "
            "(thư viện không có âm phù hợp để dùng)."
        )
    clips.sort(key=lambda c: c.start)
    return clips, notes
