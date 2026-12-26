"""Controlled vocabularies, synonyms and offline "semantic" query expansion.

The audio library does not require the user to tag everything perfectly: file
and folder names are tokenised, mapped to sound-effect / music categories and
expanded with a small synonym graph so queries such as "calm forest morning"
match assets tagged ``nature``, ``birds`` or ``forest_ambience``.
"""

from __future__ import annotations

import re
from typing import Iterable

_TOKEN_RE = re.compile(r"[a-z0-9]+")

SFX_CATEGORIES = ["transitions", "impacts", "ui", "real_world", "emotional"]
MUSIC_CATEGORIES = [
    "cinematic", "emotional", "corporate", "documentary", "energetic",
    "dramatic", "suspense", "minimal", "inspirational", "comedy",
]
MUSIC_MOODS = MUSIC_CATEGORIES + ["uplifting", "calm", "happy"]
AMBIENT_ENVIRONMENTS = [
    "forest", "beach", "city", "office", "restaurant", "factory",
    "rain", "night", "wind", "indoor", "outdoor", "nature",
]

SFX_KEYWORDS: dict[str, list[str]] = {
    "transitions": [
        "whoosh", "swoosh", "swipe", "swish", "transition", "pass", "flyby",
        "reverse", "riser", "rise", "build", "build up", "buildup", "sweep", "swell",
    ],
    "impacts": [
        "impact", "boom", "punch", "hit", "thud", "kick", "slam", "bass", "drop",
        "sub", "knock", "crash", "smash", "strike",
    ],
    "ui": [
        "pop", "click", "tick", "notification", "notify", "alert", "ding", "chime",
        "bell", "glitch", "digital", "interface", "ui", "blip", "beep", "button", "tap",
    ],
    "real_world": [
        "footsteps", "footstep", "step", "steps", "walking", "door", "doors", "creak",
        "car", "vehicle", "engine", "traffic", "typing", "keyboard", "keys", "machine",
        "machinery", "object", "cloth", "paper", "water", "pour", "glass", "drawer",
        "switch", "zip", "pen", "writing",
    ],
    "emotional": [
        "suspense", "tension", "tense", "surprise", "stab", "accent", "sting", "drone",
        "emotional", "drama", "dramatic", "boing", "cartoon", "comedy",
    ],
}

MUSIC_KEYWORDS: dict[str, list[str]] = {
    "cinematic": ["cinematic", "epic", "orchestral", "trailer", "film", "score", "strings", "brass", "swell"],
    "emotional": ["emotional", "sad", "piano", "touching", "melancholy", "heartfelt", "tender"],
    "corporate": ["corporate", "business", "clean", "professional", "modern", "tech", "office"],
    "documentary": ["documentary", "reflective", "underscore", "thoughtful", "discovery", "warm"],
    "energetic": ["energetic", "upbeat", "fast", "driving", "power", "sport", "action", "workout", "pulse"],
    "dramatic": ["dramatic", "intense", "powerful", "dark", "pulse"],
    "suspense": ["suspense", "tense", "tension", "thriller", "eerie", "mystery", "drone"],
    "minimal": ["minimal", "minimalist", "sparse", "simple", "soft", "keys"],
    "inspirational": ["inspirational", "inspiring", "motivation", "motivational", "uplift", "uplifting", "hope", "triumph"],
    "comedy": ["comedy", "funny", "quirky", "playful", "cartoon", "humorous", "pizzicato", "lighthearted"],
}

MOOD_WORDS = sorted({w for words in MUSIC_KEYWORDS.values() for w in words} | {
    "calm", "happy", "peaceful", "relaxing", "bright", "cheerful", "hopeful", "epic",
})

SYNONYMS: dict[str, list[str]] = {
    # transitions
    "whoosh": ["swoosh", "swish", "swipe", "pass", "flyby"],
    "swoosh": ["whoosh", "swish", "swipe"],
    "swipe": ["whoosh", "swish", "swoosh"],
    "riser": ["rise", "build", "buildup", "uplift", "sweep"],
    "reverse": ["swell", "reversed"],
    "swell": ["riser", "reverse", "crescendo"],
    # impacts
    "impact": ["boom", "hit", "thud", "punch", "slam", "strike"],
    "boom": ["impact", "thud", "sub"],
    "punch": ["hit", "impact", "thump"],
    "hit": ["impact", "strike", "slam"],
    "bass": ["sub", "bass drop", "drop"],
    # ui
    "pop": ["blip", "bubble", "pluck"],
    "click": ["tick", "tap", "button"],
    "notification": ["alert", "ding", "chime", "bell"],
    "glitch": ["digital", "error", "static", "interface"],
    # real world
    "footsteps": ["footstep", "steps", "walking", "feet"],
    "door": ["doors", "open", "close", "creak", "knock"],
    "car": ["vehicle", "engine", "traffic", "road"],
    "typing": ["keyboard", "keys", "typewriter"],
    "object": ["item", "thing", "prop"],
    # environments / ambience
    "forest": ["woods", "woodland", "nature", "trees", "birds"],
    "birds": ["birdsong", "chirp", "chirping", "forest"],
    "wind": ["breeze", "gust", "windy"],
    "leaves": ["rustle", "foliage", "trees"],
    "city": ["urban", "street", "traffic", "crowd", "town"],
    "traffic": ["cars", "city", "road", "street"],
    "office": ["room tone", "roomtone", "keyboard", "computer", "workplace"],
    "restaurant": ["cafe", "crowd", "dishes", "kitchen", "bistro"],
    "beach": ["ocean", "waves", "sea", "surf", "coast"],
    "waves": ["ocean", "sea", "beach", "surf"],
    "ocean": ["waves", "sea", "beach"],
    "factory": ["industrial", "machinery", "machine", "plant"],
    "rain": ["rainfall", "storm", "shower", "drizzle"],
    "thunder": ["storm", "rumble"],
    "night": ["crickets", "owl", "nocturnal", "evening"],
    "indoor": ["room tone", "roomtone", "interior", "inside"],
    "outdoor": ["exterior", "outside", "open air"],
    "ambience": ["ambient", "atmosphere", "background", "bed"],
    "ambient": ["ambience", "atmosphere", "bed"],
    "room": ["roomtone", "interior", "tone"],
    "tone": ["roomtone", "room tone", "ambience"],
    # music moods
    "suspense": ["tense", "tension", "eerie", "mystery", "thriller"],
    "tension": ["suspense", "tense", "dramatic"],
    "surprise": ["stab", "accent", "shock", "sting"],
    "dramatic": ["cinematic", "epic", "trailer", "intense"],
    "funny": ["comedy", "cartoon", "quirky", "playful"],
    "comedy": ["funny", "cartoon", "quirky", "playful"],
    "uplifting": ["happy", "bright", "positive", "inspiring", "cheerful"],
    "happy": ["uplifting", "bright", "cheerful", "joyful"],
    "energetic": ["upbeat", "fast", "driving", "power", "action"],
    "calm": ["relaxing", "peaceful", "gentle", "soft", "quiet"],
    "emotional": ["sad", "touching", "piano", "melancholy", "heartfelt"],
    "inspirational": ["uplifting", "motivational", "hope", "inspiring"],
    "minimal": ["minimalist", "sparse", "simple"],
    "corporate": ["business", "clean", "professional", "modern"],
    "documentary": ["reflective", "underscore", "thoughtful", "warm"],
    "cinematic": ["epic", "trailer", "orchestral", "film", "score"],
    "epic": ["cinematic", "trailer", "orchestral"],
    "sad": ["emotional", "melancholy", "touching"],
    "inspiring": ["inspirational", "uplifting", "motivational"],
}


def tokenize(text: str) -> list[str]:
    raw = _TOKEN_RE.findall(str(text or "").lower())
    tokens: list[str] = [t for t in raw if len(t) >= 2 or t.isdigit()]
    # joined bigrams help matching "room tone" with "roomtone"
    for a, b in zip(raw, raw[1:]):
        tokens.append(a + b)
    return tokens


def expand_tokens(tokens: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        for cand in [tok] + SYNONYMS.get(tok, []):
            for piece in tokenize(cand):
                if piece not in seen:
                    seen.add(piece)
                    out.append(piece)
    return out


def _score_category(text_tokens: Iterable[str], table: dict[str, list[str]]) -> str:
    tokens = set(text_tokens)
    best_cat, best_hits = "", 0
    for cat, words in table.items():
        hits = 0
        for word in words:
            if word in tokens or any(w in tokens for w in tokenize(word)):
                hits += 1
        if hits > best_hits:
            best_cat, best_hits = cat, hits
    return best_cat if best_hits > 0 else ""


def infer_sfx_category(tokens: Iterable[str]) -> str:
    return _score_category(tokens, SFX_KEYWORDS) or "uncategorized"


def infer_music_category(tokens: Iterable[str]) -> str:
    return _score_category(tokens, MUSIC_KEYWORDS)


def infer_mood(tokens: Iterable[str]) -> str:
    token_set = set(tokens)
    for mood in MUSIC_MOODS:
        if mood in token_set:
            return mood
    for word in MOOD_WORDS:
        if word in token_set:
            return word
    return ""


def infer_environment(tokens: Iterable[str]) -> str:
    token_set = set(tokens)
    for env in AMBIENT_ENVIRONMENTS:
        if env in token_set:
            return env
    return ""
