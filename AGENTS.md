# Instructions for AI coding agents

These rules apply to any AI agent (Codex, Claude Code or others) working in this repository.

- Read [README.md](README.md), [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) and
  [docs/UPSTREAM.md](docs/UPSTREAM.md) first. Plans are in [ROADMAP.md](ROADMAP.md).
- Work on a `feat/*` or `fix/*` branch from `develop`. Never commit to `main`, push, open pull
  requests or publish releases unless the human you work for asks.
- Prefer targeted patches over rewrites, preserve existing behaviour, and run the test suite for every
  code change. Add a test for each bug fix when feasible. Report failures with their output.
- Never modify the LUK.GG core in this repository; Studio uses the user's installed official core.
- Never touch a user's live installation, game files or the official core's backups while developing.
  Use a separate test install. Game-file changes need the game and the official launcher closed.
- Never commit game files or game-derived binaries, saved edits, presets, logs, diagnostics,
  credentials, personal data, absolute local paths, or third-party code without a compatible license.
- Escape carefully: in Windows shells, backslash sequences such as `\a` in paths can turn into
  control characters. Edit such text with an editor tool or a script file, then check the bytes.
- Do not use paid services or separately billed APIs without the human's approval.
