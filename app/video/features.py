"""Local (offline) visual feature extraction and heuristic scene classification.

Colour statistics + motion give rough environment guesses when no AI vision
model is configured.  They are deliberately reported with low confidence and
``source="heuristic"``: for reliable people/object/action understanding connect
an AI vision provider (see docs/AI_PROVIDERS.md).
"""

from __future__ import annotations

from typing import Any, Iterable

import numpy as np

from app.core.util import clamp


def _require_cv2():
    import cv2
    return cv2


def frame_features(frame: np.ndarray) -> dict:
    """Colour / brightness / colourfulness / edge statistics for one BGR frame."""
    cv2 = _require_cv2()
    if frame is None or getattr(frame, "size", 0) == 0:
        return {}
    small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV).astype(np.float32)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    bgr = small.astype(np.float32)
    b, g, r = bgr[..., 0], bgr[..., 1], bgr[..., 2]
    rg = r - g
    yb = 0.5 * (r + g) - b
    colorfulness = float(np.sqrt(rg.std() ** 2 + yb.std() ** 2) + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 80, 160)
    return {
        "brightness": float(v.mean() / 255.0),
        "saturation": float(s.mean() / 255.0),
        "colorfulness": float(clamp(colorfulness / 110.0, 0.0, 1.0)),
        "green_ratio": float(np.mean((h >= 35) & (h <= 85) & (s > 60) & (v > 40))),
        "blue_ratio": float(np.mean((h >= 90) & (h <= 130) & (s > 50) & (v > 60))),
        "warm_ratio": float(np.mean(((h < 25) | (h > 170)) & (s > 70) & (v > 60))),
        "gray_ratio": float(np.mean((s < 40) & (v > 50))),
        "dark_ratio": float(np.mean(v < 45)),
        "edge_density": float(np.mean(edges > 0) / 2.0),
    }


def aggregate_features(feature_list: Iterable[dict]) -> dict:
    items = [f for f in feature_list if f]
    if not items:
        return {}
    keys = set().union(*[set(f.keys()) for f in items])
    return {k: round(float(np.mean([f.get(k, 0.0) for f in items])), 4) for k in keys}


def classify_environment(features: dict) -> tuple[str, float, str]:
    """Return ``(environment, confidence, reason_fragment)`` from colour heuristics."""
    if not features:
        return "unknown", 0.0, "no visual features"
    brightness = float(features.get("brightness", 0.4))
    saturation = float(features.get("saturation", 0.3))
    green = float(features.get("green_ratio", 0.0))
    blue = float(features.get("blue_ratio", 0.0))
    gray = float(features.get("gray_ratio", 0.0))
    dark = float(features.get("dark_ratio", 0.0))
    warm = float(features.get("warm_ratio", 0.0))
    if green > 0.22:
        return "forest", 0.5, "green vegetation colours"
    if blue > 0.45 and brightness > 0.35:
        return "outdoor", 0.35, "blue / open-sky tones"
    if dark > 0.55:
        return "night", 0.4, "dark low-key image"
    if gray > 0.30 and 0.24 < brightness < 0.68:
        return "city", 0.4, "grey urban-like tones"
    if brightness > 0.66 and saturation < 0.18:
        return "office", 0.4, "bright, low-saturation interior look"
    if warm > 0.35 and brightness < 0.45:
        return "indoor", 0.3, "dim warm interior colours"
    if saturation < 0.15:
        return "indoor", 0.25, "low-saturation image"
    return "unknown", 0.1, "no clear environment cue"


def heuristic_description(environment: str, confidence: float, reason: str, features: dict, motion: float) -> str:
    brightness = int(round(float(features.get("brightness", 0.0)) * 255))
    motion_label = "low" if motion < 0.15 else ("medium" if motion < 0.45 else "high")
    if environment == "unknown":
        return (
            f"Local heuristic analysis: environment unclear (brightness {brightness}/255, {motion_label} motion). "
            "Connect an AI vision provider for scene understanding."
        )
    return (
        f"Local heuristic analysis: likely {environment} ({reason}, confidence {confidence:.0%}); "
        f"brightness {brightness}/255, {motion_label} visual motion. "
        "Connect an AI vision provider for reliable people/object/action detection."
    )


def summarize_features(features: dict) -> dict:
    """Round feature dict for JSON storage."""
    return {k: round(float(v), 4) for k, v in (features or {}).items() if isinstance(v, (int, float))}


def mean_motion(motion_curve: list[dict], t0: float, t1: float) -> float:
    values = [float(p.get("v", 0.0)) for p in motion_curve if t0 <= float(p.get("t", 0.0)) < t1]
    return float(np.mean(values)) if values else 0.0
