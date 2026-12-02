# Contributing to LUK.GG Studio

Thanks for helping! Studio is a small project, so the workflow is kept simple.

## Licensing of contributions

By opening a pull request you agree that your contribution is submitted under the project's
[MIT License](LICENSE). No other paperwork is needed. Only submit code you wrote or may share under
MIT, and name any third-party source you adapted, with its license, in the pull request.

Never commit:
- game files, extracted textures, models, renders, captures or other game-derived binaries;
- your saved edits, presets, profiles, settings, logs or diagnostic reports;
- credentials, tokens, signing keys or personal data;
- absolute paths from your own PC;
- LUK.GG modules or other code whose author has not agreed to its publication.

## Branches

| Branch | Purpose |
|---|---|
| `main` | Accepted releases only. Each release is tagged (`v0.1.0-alpha.7`, …). |
| `develop` | Integration branch for the next release. Pull requests target `develop`. |
| `feat/<short-name>` | One feature or investigation. |
| `fix/<short-name>` | One bug fix. |

1. Fork the repository (or, for maintainers, branch from `develop`).
2. Keep one change per pull request, with a short description, the issue it closes and how you
   tested it.
3. Run the tests (below) and add or extend a test for a bug fix when you can.
4. A maintainer reviews and merges into `develop`. A release is merged from `develop` into `main`
   only after it passes testing.

## Building and testing

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). In short, with the editing runtime that
`studio/setup.ps1` installs:

```powershell
$env:LUKGG_EDITOR_SOURCE = (Resolve-Path studio/editor-overlay).Path
$env:PYTHONPATH = $env:LUKGG_EDITOR_SOURCE
$env:STUDIO_TEST_ROOT = "<an empty test folder>"; $env:LUKGG_TEST_ROOT = $env:STUDIO_TEST_ROOT
& "<install>\Components\Editor\python\python.exe" -X utf8 -m unittest discover -s studio/tests -p "test_*.py"
```

Tests never start the game or change game files. Tests that need the official LUK.GG core, Node or
maintainer-only tools skip themselves when those are missing.

## Style

- Prefer small, targeted changes over rewrites, and keep existing behaviour unless the change is the
  point.
- The desktop is C# 5 (compiled by Windows' built-in .NET Framework compiler); the backend is
  Python 3.13; Blender scripts run inside Studio's managed Blender 5.3.
- Changes to the LUK.GG core belong in the original repository,
  [luk-gg/azur-promilia-jp-mods](https://github.com/luk-gg/azur-promilia-jp-mods).

## Reporting bugs and ideas

Use the issue templates. For a bug, Studio's *About › Report a bug › Copy summary* fills in most of
the details. Review a diagnostic ZIP before attaching it.
