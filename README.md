# LUK.GG Studio

A Windows companion app for **Azur Promilia (JP)** and the
[LUK.GG mods](https://github.com/luk-gg/azur-promilia-jp-mods): edit characters in Blender, choose
which outfit or character each outfit slot shows, then prepare and start the game with those
changes. Studio restores the game files after the game closes.

> **Private alpha (0.1.0-alpha.7).** Expect bugs. Installation has been validated in an isolated
> test environment; testing on an independent PC is still pending. Studio is **unofficial** and not
> affiliated with the game's publisher.

## Features

- **Characters:** one preview per character with three controls:
  - **EDIT** opens the outfit in Blender with Studio's body, height, proportion, clothing and jiggle
    controls, plus presets.
  - **OUTFIT** picks the slot: gameplay outfits, pajamas and donor-only variants.
  - **REPLACE** shows another outfit or another character in that slot. Skills, stats, voice and
    story stay with the original character.
- **Play:** switch edits and replacements on or off per character. **Prepare** builds only what
  changed, and **Start** launches the game. A session watcher restores the original files afterwards.
- **Shared LUK.GG settings:** language, camera options, the in-game Wiki shortcut and the settings of
  every installed LUK.GG module, read from each module's own metadata.
- **Safety:** journaled game-file changes with recovery, protection of the official LUK.GG backups,
  and a read-only update check against the official signed release.
- **Bug reports:** a redacted diagnostic ZIP or a Markdown summary. Nothing is uploaded.

## Screenshots

None are published yet: Studio's pages show character artwork taken from the user's own game files,
and screenshots are added only once they are cleared for redistribution.

## Requirements

- Windows 10 or 11 (64-bit) with .NET Framework 4.x (included with Windows), about 6 GB free disk
  space, and an internet connection during setup.
- Azur Promilia (JP), installed with the official game launcher and started once.
- The official LUK.GG mods (core 0.5.0 or newer), installed with the official
  `windows-install-azuprojp-mods.bat`.

Setup downloads the pinned Python/Blender editing runtime and Node.js and checks their SHA-256. You
don't install them yourself.

## Installation

From a release ZIP (see *Releases*) or a clone of this repository, with the game and the official
launcher closed:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\studio\setup.ps1 -InstallRoot "$env:LOCALAPPDATA\Programs\LUK.GG Studio" -DownloadRoot "$env:TEMP\LUK.GG Studio setup"
```

Then start `LUK.GG.exe` in the install folder and open **About › Setup check**. The full tester
guide, with first run, troubleshooting and uninstalling, is [studio/TESTERS.md](studio/TESTERS.md).
The independent-PC checklist is [studio/TESTER_CHECKLIST.md](studio/TESTER_CHECKLIST.md).

## Relationship to the original LUK.GG project

Studio is a **companion application** to
[luk-gg/azur-promilia-jp-mods](https://github.com/luk-gg/azur-promilia-jp-mods), developed with the
full permission of the LUK.GG collaborators. It does not contain or replace the LUK.GG core:

- It uses the core installed by the official installer (`%LOCALAPPDATA%\luk-mods\azur-promilia-jp`)
  as the source of truth for game discovery, module settings and builds.
- Official updates stay with the official launcher and its signed-update mechanism. Studio only runs
  a read-only check.
- Contributions to the core itself go to the original repository.

Details are in [docs/UPSTREAM.md](docs/UPSTREAM.md).

## Credits

- **AP Mod Launcher** by the AP-Modding contributors
  ([ph1-st/ap-mod-launcher](https://github.com/ph1-st/ap-mod-launcher), MIT): Studio's Blender
  editing and asset-building tools are a modified fork of its editing components.
- **LUK.GG** ([luk-gg/azur-promilia-jp-mods](https://github.com/luk-gg/azur-promilia-jp-mods)): the
  mod core, English translation, camera options and in-game Wiki that Studio works with.

## Known limitations

- **In-game Wiki:** in games started from Studio, the Wiki usually does not open, because the official
  launcher program it runs in requires administrator rights. It works in games started from the
  official launcher. (Changing the Wiki shortcut works since alpha.6.)
- Replacements keep the original character's skills, but gameplay animations are not retargeted yet,
  so poses, blocking and weapons can look wrong. An edited donor also changes the donor's own outfit
  (planned: Batch B).
- Dorm interactions, per-replacement voice and Attunement artwork are not supported (planned: Batch C).
- Some rigs still show proportion or deformation problems. XXMI and native INI mods are not supported.

The full list is in [studio/TESTERS.md](studio/TESTERS.md#11-known-limitations), and plans are in
[ROADMAP.md](ROADMAP.md).

## Reporting bugs

In Studio, use **About › Report a bug**: *Copy summary* gives text you can paste into a
[bug report](../../issues/new?template=bug_report.md). Attach a diagnostic ZIP only after reviewing
it, and only if asked. Never attach game files, extracted pictures or Blender projects.

## Contributing

Pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Contributions are accepted under
the MIT License.

## Licensing

- Studio's original source code is under the [MIT License](LICENSE).
- Third-party components keep their own licenses: the AP Mod Launcher tools (MIT), and the
  separately downloaded Blender (GPL-3.0-or-later), Python, Python packages and Node.js. See
  [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
- Studio's license does **not** cover Azur Promilia or its content, the LUK.GG core or its modules,
  or game-derived data. No game files are included.

## Disclaimer

Modifying game files can break the game until it is repaired and may be against the game's terms of
service. Use an account you are willing to risk. Studio never touches login, accounts, network
traffic or anti-cheat, and it restores its changes after the game closes, but it comes with no
warranty (see [LICENSE](LICENSE)). Azur Promilia and its content belong to their respective owners.
