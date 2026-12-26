# AI Providers

AI providers are **optional**. With all providers set to `none` the application
runs completely offline:

- scene detection + motion curve (OpenCV),
- colour/motion heuristics for environment/emotion (clearly labelled
  `heuristic`),
- speech-activity heuristic from the audio band ratio,
- library-driven music/SFX/ambience direction and the full mixing/mastering/QC
  pipeline.

Connecting providers unlocks: people/objects/actions/environment detection per
scene (vision), transcript (speech-to-text), and an emotional-arc / sound-plan
pass (language model).

> **Verification note:** the HTTP client, prompts, caching and response
> application are covered by automated tests with a mocked HTTP layer. Real
> provider endpoints have not been called in CI (no keys/network there). Treat
> the first live call as unverified until you try it with your own key.

## 1. How to configure

Three equivalent ways (highest precedence first):

1. **Environment variables / `.env`** — copy `.env.example` to `.env` and edit.
   Variables: `AAD_VISION_*`, `AAD_LLM_*`, `AAD_STT_*`,
   `AAD_WHISPER_MODEL/DEVICE/COMPUTE_TYPE`, `AAD_FFMPEG`, `AAD_FFPROBE`,
   `AAD_HOME`, `AAD_LIBRARY_DB`.
2. **Local config file** — written by the desktop **Settings → AI Providers**
   dialog to `~/.ai_audio_director/config.json` (owner-only permissions on
   POSIX). API keys are stored only there, never in the repository.
3. **Defaults** — all providers `none`.

## 2. Provider types

| Role | `provider` values | Required fields | What it does |
|---|---|---|---|
| Vision | `none`, `openai_compatible` | base URL, model (API key optional for local servers) | Sends 1–3 sampled JPEG frames per scene + transcript text; expects a JSON object: description, location, environment, indoor, people, objects, actions, vehicles, nature, machines, events, emotion, mood, energy, importance, music_needed, `sfx_moments` (time, category, keywords, intensity, reason), notes. |
| Language model | `none`, `openai_compatible` | base URL, model | One call per analysis with scene summaries + transcript; returns summary, emotional_arc, per-scene emotion/mood/importance/music_needed/notes, key_moments, music_hints, sfx_hints. |
| Speech-to-text | `none`, `openai_compatible`, `faster_whisper` | base URL+model (API) or model size (local) | Transcribes dialogue to timestamped segments (sentence split, emphasis / key-statement scoring). |

All `openai_compatible` calls use `POST {base_url}/chat/completions` (with
`response_format={"type":"json_object"}`, automatically retried without it when
a server rejects the parameter) and, for transcription,
`POST {base_url}/audio/transcriptions` (multipart, `response_format=verbose_json`).
Requests time out after 90 s and retry transient errors (408/409/425/429/5xx,
network errors) up to 3 attempts.

## 3. Examples

### OpenAI (or any hosted OpenAI-compatible gateway)

```dotenv
AAD_VISION_PROVIDER=openai_compatible
AAD_VISION_BASE_URL=https://api.openai.com/v1
AAD_VISION_MODEL=<a vision-capable model available on your account>
AAD_VISION_API_KEY=sk-...

AAD_LLM_PROVIDER=openai_compatible
AAD_LLM_BASE_URL=https://api.openai.com/v1
AAD_LLM_MODEL=<a chat model available on your account>
AAD_LLM_API_KEY=sk-...

AAD_STT_PROVIDER=openai_compatible
AAD_STT_BASE_URL=https://api.openai.com/v1
AAD_STT_MODEL=whisper-1
AAD_STT_API_KEY=sk-...
```

### Local servers (no cloud, no key)

```dotenv
# Ollama (LLM)
AAD_LLM_PROVIDER=openai_compatible
AAD_LLM_BASE_URL=http://localhost:11434/v1
AAD_LLM_MODEL=llama3.2

# vLLM / LM Studio with a vision model
AAD_VISION_PROVIDER=openai_compatible
AAD_VISION_BASE_URL=http://localhost:8000/v1
AAD_VISION_MODEL=Qwen/Qwen2.5-VL-7B-Instruct
```

Local servers usually ignore the API key; leave `AAD_*_API_KEY` empty.

### Local speech-to-text with faster-whisper

```bash
pip install -r requirements-optional.txt
```

```dotenv
AAD_STT_PROVIDER=faster_whisper
AAD_WHISPER_MODEL=small          # tiny | base | small | medium | large-v3
AAD_WHISPER_DEVICE=auto          # auto | cpu | cuda
AAD_WHISPER_COMPUTE_TYPE=int8    # int8 | float16 | float32
```

The model is downloaded by `faster-whisper` on first use (needs internet once).
If the package is missing the transcript step is skipped with a note in
`provider_info.stt.note`.

## 4. Cost optimisation & caching

- **Frame sampling** — at most 3 resized JPEG frames (max 768 px wide, quality
  82) per scene, never every frame.
- **Per-scene vision cache** — keyed by provider identity + SHA-256 of the frame
  bytes + scene time range + transcript snippet (`cache/ai_scene`).
- **LLM arc cache** — keyed by provider identity + video fingerprint + duration
  (`cache/ai_arc`).
- **Transcript cache** — keyed by provider identity + video fingerprint
  (`cache/transcript`); the 16 kHz mono WAV for the Whisper API is cached too.
- **Whole-analysis cache** — keyed by analyzer version + video fingerprint +
  provider identities; unchanged videos return instantly.
- **Fail-fast** — after the first vision/LLM error the provider is disabled for
  the rest of that analysis so a bad key never pays for every scene; errors are
  recorded in `provider_info.ai_errors`.

## 5. Failure behaviour

| Situation | Behaviour |
|---|---|
| Provider error (HTTP 401/429/5xx, timeout, invalid JSON) | Error recorded in `provider_info.ai_errors`; analysis falls back to heuristics for the affected part; the pipeline never crashes. |
| Missing API key for a remote endpoint | Request sent without `Authorization`; provider returns 401 → recorded as above. Configure the key or use a local server. |
| `faster-whisper` not installed | Transcript skipped with `stt.note` explaining how to install it. |
| Server rejects `response_format` | Chat request is retried once without `response_format`; JSON is extracted from the reply (fences/chatter tolerated). |

## 6. Privacy

- Video frames, audio snippets and transcripts are sent only to the provider
  you configure, only when analysis runs and the provider is enabled.
- No telemetry, no automatic uploads; the offline mode sends nothing.
- API keys live in environment variables or the local config file outside the
  repository (`.gitignore` blocks `.env`).

## 7. Schema reference

Vision prompt schema (`app/ai/prompts.py: SCENE_SCHEMA`) and the LLM arc schema
(`EMOTION_SYSTEM`) are returned as JSON objects; responses are sanitised before
use: strings truncated, lists capped, numbers clamped to valid ranges,
timestamps clamped to the video, unknown environments/emotions normalised
(`app/engines/video_analyzer.py: _apply_vision`, `_apply_llm_pass`).
