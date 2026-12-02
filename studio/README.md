# LUK.GG Studio

A Windows desktop studio for Azur Promilia (JP): edit characters in Blender, choose which
appearance each outfit slot shows, then prepare and start the game. It works alongside the
LUK.GG JP mod core (English translation and camera settings) and never ships game assets.

Version: see `app/release.json` (Semantic Versioning 2.0.0; currently `0.1.0-alpha.7`). Testers: see `TESTERS.md`.

## What it does

- **Characters:** one preview per character with three controls:
  - **EDIT** opens or continues the appearance's saved Blender edit (one per appearance);
  - **OUTFIT** picks one of the character's outfit slots: gameplay outfits, pajamas, and
    donor-only model variants;
  - **REPLACE** shows another appearance (the same character's or another character's) in that
    slot. Skills, stats, voice and story stay with the original character.
- **Play:** one entry per character you configured, with a master switch (individual choices
  are kept) and each outfit's edit and replacement switches. Choices are saved automatically.
  **Prepare** builds what changed once; **Start** launches the game with the prepared files and
  a session watcher restores the game files after the game exits.
- **Blender editor:** body shape (shape engine 3 with Studio's region sliders), height and rig
  proportions (including Head width and depth), clothes and accessories, jiggle zones, presets.

Studio does not load native (INI/buffer) mods. External native mods are expected to use XXMI
once it supports Azur Promilia.

## Build and install

Windows, .NET Framework 4.x and an installed Azur Promilia JP client are required.

```powershell
& .\studio\setup.ps1 -InstallRoot '<install-dir>' -DownloadRoot '<download-dir>'
```

Setup verifies the pinned AP Mod Launcher 0.9.16 portable archive and uses only its
Python/Blender editing runtime, applies `editor-overlay`, installs the OpenJS-signed Node runtime,
and compiles the desktop. It preserves workspace data and does not start or modify the game.
Studio uses the installed official LUK.GG core (`%LOCALAPPDATA%\luk-mods\azur-promilia-jp`, or
`LUKMODS_HOME`) and never installs or repairs it; install the official mods first.

Rebuild only the desktop:

```powershell
& .\studio\build.ps1 -InstallRoot '<install-dir>'
```

## Layout

| Path | Contents |
|---|---|
| `app/WpfApp.cs`, `app/Window.xaml` | WPF desktop (C# 5, compiled with the in-box .NET Framework compiler) |
| `app/service.py`, `app/core-bridge.js` | local JSON service; bridge to the LUK.GG core (0.3–0.5 layouts) |
| `editor-overlay/ap_modding/` | catalog, outfit slots, edits, builder, staging and recovery |
| `editor-overlay/blender/` | Blender editor panels, shaping and export |
| `tests/` | automated regression tests (`python -m unittest discover -s studio/tests`) |

See the repository's `docs/DEVELOPMENT.md` (not part of tester packages) for test commands and `THIRD-PARTY-NOTICES.md` for components.
Runtime data, caches, previews, captures and user projects must never be committed.
