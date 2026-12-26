# config/

This folder is reserved for optional repository-level configuration templates.

Runtime configuration is intentionally **not** stored here:

- Local user configuration (AI providers, API keys, FFmpeg paths) lives in
  `~/.ai_audio_director/config.json` (Windows: `C:\Users\<you>\.ai_audio_director\config.json`),
  written by the Settings dialog with owner-only permissions on POSIX.
- Environment variables / a `.env` file (see `../.env.example`) override the
  local configuration. `.env` is git-ignored and must never be committed.
- Presets live in `../assets/presets/` (JSON) and can be customised freely.
