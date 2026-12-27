"""Small numpy-only image helpers.

They reproduce the handful of OpenCV operations the analysis pipeline needs
(resize, BGR→HSV, BGR→gray, 2-D H/S histogram, edge density) so scene analysis
and heuristic features keep working in packaged builds where OpenCV's video
decoder / shared libraries may be unavailable.  OpenCV stays the primary path
when it is importable; these functions are the fallback.
"""

from __future__ import annotations

import numpy as np


def resize_bgr(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    """Nearest-neighbour resize of a BGR/gray ``uint8`` image (cheap, stats-only)."""
    if frame is None or getattr(frame, "size", 0) == 0:
        return frame
    h, w = frame.shape[:2]
    if w <= 0 or h <= 0:
        return frame
    if (w, h) == (int(width), int(height)):
        return frame
    ys = np.linspace(0, h - 1, int(height)).round().astype(np.int32)
    xs = np.linspace(0, w - 1, int(width)).round().astype(np.int32)
    return frame[ys][:, xs]


def bgr_to_gray(bgr: np.ndarray) -> np.ndarray:
    """BGR ``uint8`` → gray ``uint8`` (BT.601 weights, same as OpenCV)."""
    f = bgr.astype(np.float32)
    gray = 0.114 * f[..., 0] + 0.587 * f[..., 1] + 0.299 * f[..., 2]
    return np.clip(np.round(gray), 0, 255).astype(np.uint8)


def bgr_to_hsv(bgr: np.ndarray) -> np.ndarray:
    """BGR ``uint8`` → HSV ``uint8`` with OpenCV ranges (H 0–179, S/V 0–255)."""
    f = bgr.astype(np.float32)
    b, g, r = f[..., 0], f[..., 1], f[..., 2]
    maxc = np.maximum(np.maximum(r, g), b)
    minc = np.minimum(np.minimum(r, g), b)
    delta = maxc - minc
    safe_delta = np.maximum(delta, 1e-6)
    safe_max = np.maximum(maxc, 1e-6)

    s = np.where(maxc > 0, delta / safe_max, 0.0) * 255.0
    rc = np.where(delta > 0, (maxc - r) / safe_delta, 0.0)
    gc = np.where(delta > 0, (maxc - g) / safe_delta, 0.0)
    bc = np.where(delta > 0, (maxc - b) / safe_delta, 0.0)
    h = np.where(
        maxc == r, bc - gc,
        np.where(maxc == g, 2.0 + rc - bc, 4.0 + gc - rc),
    )
    h = np.where(delta > 0, (h / 6.0) % 1.0, 0.0) * 180.0

    out = np.stack([h, s, maxc], axis=-1)
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def hs_histogram(hsv: np.ndarray, h_bins: int = 24, s_bins: int = 12) -> np.ndarray:
    """Normalised 2-D hue/saturation histogram (same bins as ``cv2.calcHist``)."""
    if hsv is None or getattr(hsv, "size", 0) == 0:
        return np.zeros(h_bins * s_bins, dtype=np.float32)
    h = hsv[..., 0].astype(np.int32)
    s = hsv[..., 1].astype(np.int32)
    hi = np.clip(h * h_bins // 180, 0, h_bins - 1)
    si = np.clip(s * s_bins // 256, 0, s_bins - 1)
    hist = np.bincount((hi * s_bins + si).ravel(), minlength=h_bins * s_bins).astype(np.float32)
    return hist / (float(hist.sum()) + 1e-6)


def edge_density(gray_u8: np.ndarray, threshold: float = 80.0) -> float:
    """Fraction of pixels with a strong horizontal/vertical gradient (0..1)."""
    if gray_u8 is None or getattr(gray_u8, "size", 0) == 0:
        return 0.0
    g = gray_u8.astype(np.float32)
    gx = np.abs(np.diff(g, axis=1, prepend=g[:, :1]))
    gy = np.abs(np.diff(g, axis=0, prepend=g[:1, :]))
    return float(np.mean((gx + gy) > threshold))
