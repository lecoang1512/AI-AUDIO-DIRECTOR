"""Prompts and JSON schemas for the optional AI vision / language-model passes."""

from __future__ import annotations

ENVIRONMENTS = [
    "forest", "beach", "city", "office", "restaurant", "factory", "rain",
    "night", "indoor", "outdoor", "nature", "unknown",
]

SCENE_ANALYSIS_SYSTEM = """You are a senior film sound designer and video analyst working inside an AI Audio Director application.
You analyse sampled frames of ONE video scene and return structured JSON that a sound-design engine will use to choose music, sound effects and ambience.

Rules:
- Be concrete and grounded in what is visible. Never invent objects you cannot see.
- Return ONLY a single JSON object (no markdown, no commentary) matching the schema exactly.
- All timestamps are absolute seconds from the start of the whole video.
- Use the controlled vocabulary given for environment and emotion.
- Suggest sound effects only where they genuinely improve the scene (max 4). Silence is often better than clutter.
- Keep every string short (max ~140 characters)."""

SCENE_SCHEMA = """{
  "description": "1-2 sentences describing the visible scene and action",
  "location": "short location label",
  "environment": "one of: forest, beach, city, office, restaurant, factory, rain, night, indoor, outdoor, nature, unknown",
  "indoor": true | false | null,
  "people": ["..."],
  "objects": ["..."],
  "actions": ["..."],
  "vehicles": ["..."],
  "nature": ["..."],
  "machines": ["..."],
  "events": ["important visual events in order"],
  "emotion": "one of: happy, sad, exciting, suspenseful, dramatic, funny, inspirational, calm, tense, neutral",
  "mood": "music mood label (cinematic, emotional, corporate, documentary, energetic, dramatic, suspense, minimal, inspirational, comedy, uplifting, calm)",
  "energy": 0.0,
  "importance": 0.0,
  "music_needed": true,
  "sfx_moments": [
    {"time": 0.0, "category": "transitions|impacts|ui|real_world|emotional", "keywords": ["..."], "intensity": 0.5, "reason": "why this sound improves the scene"}
  ],
  "notes": "brief sound design note"
}"""


def scene_analysis_prompt(index: int, start: float, end: float, transcript_text: str, heuristic_note: str = "") -> str:
    transcript_block = transcript_text.strip() if transcript_text.strip() else "(no speech recognised in this scene)"
    extra = f"\nLocal colour/motion hint (may be wrong): {heuristic_note}" if heuristic_note else ""
    return (
        f"Scene {index + 1}: absolute time {start:.2f}s to {end:.2f}s (duration {end - start:.2f}s).\n"
        f"Dialogue transcript for this scene:\n{transcript_block}{extra}\n\n"
        f"Analyse the attached frames (sampled across the scene) and return JSON with this schema:\n{SCENE_SCHEMA}"
    )


EMOTION_SYSTEM = """You are the supervising sound designer of a film. You receive a scene-by-scene summary of a video (with transcript excerpts) and plan its emotional and sonic arc.

Return ONLY a single JSON object (no markdown) with this exact shape:
{
  "summary": "2-3 sentence overview of the video and its sound-design potential",
  "emotional_arc": "e.g. calm -> curious -> exciting -> inspirational",
  "scenes": [{"index": 0, "emotion": "happy|sad|exciting|suspenseful|dramatic|funny|inspirational|calm|tense|neutral", "mood": "music mood label", "importance": 0.0, "music_needed": true, "notes": "short"}],
  "key_moments": [{"time": 0.0, "end": 0.0, "type": "opening|reveal|statement|transition|peak|silence|ending", "description": "short", "importance": 0.0}],
  "music_hints": [{"start": 0.0, "end": 0.0, "mood": "label", "intensity": 0.0, "note": "short"}],
  "sfx_hints": [{"time": 0.0, "category": "transitions|impacts|ui|real_world|emotional", "keywords": ["..."], "intensity": 0.0, "reason": "why"}]
}

Rules:
- importance, intensity and energy are numbers from 0.0 to 1.0.
- Recommend silence (music_needed false) when it is dramatically stronger than music.
- Keep sfx_hints focused on a handful of truly valuable moments (not every second).
- Use the same controlled emotion vocabulary as above. Keep strings short."""


def emotion_pass_prompt(scenes_text: str, transcript_text: str, duration: float) -> str:
    transcript_block = transcript_text.strip()[:6000] if transcript_text.strip() else "(no transcript available)"
    return (
        f"Video duration: {duration:.2f} seconds.\n\nSCENES:\n{scenes_text}\n\nTRANSCRIPT:\n{transcript_block}\n\n"
        "Design the emotional arc and return the JSON object described in the system prompt."
    )
