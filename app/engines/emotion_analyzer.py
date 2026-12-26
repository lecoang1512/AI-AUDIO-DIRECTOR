"""Emotion analysis: LLM results (applied in the video analyzer) + offline heuristics."""

from __future__ import annotations

import re

from app.audio.taxonomy import MUSIC_MOODS

EMOTION_TO_MOOD: dict[str, list[str]] = {
    "happy": ["uplifting", "energetic", "corporate", "comedy"],
    "sad": ["emotional", "cinematic", "minimal"],
    "exciting": ["energetic", "cinematic", "dramatic"],
    "suspenseful": ["suspense", "dramatic"],
    "dramatic": ["dramatic", "cinematic"],
    "funny": ["comedy"],
    "inspirational": ["inspirational", "uplifting", "cinematic"],
    "calm": ["calm", "minimal", "documentary"],
    "tense": ["suspense", "dramatic"],
    "neutral": ["documentary", "corporate", "minimal"],
}

_EMOTION_ALIASES = {
    "excited": "exciting", "exciting": "exciting", "exciting.": "exciting",
    "suspense": "suspenseful", "suspenseful": "suspenseful", "tense": "tense",
    "tension": "tense", "funny": "funny", "humorous": "funny", "comedy": "funny",
    "inspiring": "inspirational", "inspirational": "inspirational",
    "dramatic": "dramatic", "calm": "calm", "peaceful": "calm", "happy": "happy",
    "sad": "sad", "neutral": "neutral",
}

_MOOD_ALIASES = {
    "suspenseful": "suspense", "tense": "suspense", "tension": "suspense",
    "funny": "comedy", "happy": "uplifting", "upbeat": "energetic",
    "inspiring": "inspirational", "minimalist": "minimal", "epic": "cinematic",
    "tense_dark": "dramatic", "energetic": "energetic",
}

_ALLOWED_MOODS = set(MUSIC_MOODS) | {"documentary", "corporate", "minimal", "cinematic", "emotional", "comedy", "suspense", "dramatic", "inspirational", "energetic"}

POSITIVE_WORDS = {
    "great", "amazing", "love", "loved", "happy", "wonderful", "best", "success", "win", "wins",
    "beautiful", "awesome", "excellent", "perfect", "enjoy", "fun", "brilliant", "fantastic", "good", "nice",
}
NEGATIVE_WORDS = {
    "sad", "lost", "death", "die", "cry", "war", "hate", "fail", "failed", "danger", "fear",
    "afraid", "pain", "hurt", "bad", "worse", "worst", "problem", "wrong", "scared", "terrible",
}
FUNNY_WORDS = {"haha", "hahaha", "funny", "joke", "lol", "laugh", "laughing", "hilarious", "ridiculous", "comedy"}
TENSE_WORDS = {"danger", "careful", "quiet", "run", "hurry", "warning", "beware", "watch out", "suddenly", "tense", "scared", "fear"}
INSPIRE_WORDS = {"dream", "believe", "future", "possible", "change", "hope", "journey", "together", "inspire", "inspiration", "achieve", "goal", "never give up"}


def text_cues(text: str) -> dict:
    raw = str(text or "")
    low = raw.lower()
    words = re.findall(r"[a-z']+", low)
    word_set = set(words)

    def count(lexicon: set[str]) -> int:
        hits = 0
        for word in lexicon:
            if " " in word:
                if word in low:
                    hits += 1
            elif word in word_set:
                hits += 1
        return hits

    return {
        "positive": count(POSITIVE_WORDS),
        "negative": count(NEGATIVE_WORDS),
        "funny": count(FUNNY_WORDS),
        "tense": count(TENSE_WORDS),
        "inspire": count(INSPIRE_WORDS),
        "exclaim": "!" in raw,
    }


def normalize_emotion(value, default: str = "neutral") -> str:
    key = str(value or "").strip().lower()
    if key in _EMOTION_ALIASES:
        return _EMOTION_ALIASES[key]
    for alias, canonical in _EMOTION_ALIASES.items():
        if alias in key:
            return canonical
    return default


def normalize_mood(value) -> str:
    key = str(value or "").strip().lower().replace(" ", "_")
    if not key:
        return ""
    key = _MOOD_ALIASES.get(key, key)
    if key in _ALLOWED_MOODS:
        return key
    for mood in _ALLOWED_MOODS:
        if mood in key:
            return mood
    return ""


def moods_for_emotion(emotion: str) -> list[str]:
    return list(EMOTION_TO_MOOD.get(normalize_emotion(emotion), EMOTION_TO_MOOD["neutral"]))


def heuristic_emotion(features: dict, text: str, speech_ratio: float = 0.0, motion: float = 0.0) -> tuple[str, float, str]:
    """Return ``(emotion, confidence, mood)`` using text cues + colour/motion heuristics."""
    cues = text_cues(text)
    if not features and not str(text or "").strip():
        return "neutral", 0.2, "documentary"
    brightness = float((features or {}).get("brightness", 0.4))
    saturation = float((features or {}).get("saturation", 0.3))
    if cues["funny"] >= 1:
        return "funny", 0.5, "comedy"
    if cues["inspire"] >= 1:
        return "inspirational", 0.45, "inspirational"
    if cues["tense"] >= 1 or (cues["negative"] >= 1 and brightness < 0.35):
        return "tense", 0.45, "suspense"
    if cues["positive"] > cues["negative"] and cues["positive"] >= 1:
        if motion > 0.45 or cues["exclaim"]:
            return "exciting", 0.45, "energetic"
        return "happy", 0.4, "uplifting"
    if cues["negative"] >= 1:
        return "sad", 0.4, "emotional"
    # visual-only heuristics (low confidence, offline)
    if motion > 0.6:
        return "exciting", 0.35, "energetic"
    if brightness < 0.28:
        return "tense", 0.3, "suspense"
    if brightness > 0.6 and saturation > 0.35 and motion > 0.25:
        return "happy", 0.3, "uplifting"
    if brightness > 0.62 and motion < 0.2:
        return "calm", 0.3, "calm"
    if brightness < 0.45 and motion < 0.15:
        return "calm", 0.25, "minimal"
    return "neutral", 0.25, "documentary"
