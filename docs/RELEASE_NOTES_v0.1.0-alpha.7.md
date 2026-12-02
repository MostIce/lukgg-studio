# LUK.GG Studio v0.1.0-alpha.7 (pre-release, private alpha)

Internal build 1.12.0.0. First release on GitHub. **Pre-release:** expect bugs, and use an account
you are willing to risk.

> **Testing status:** accepted by the maintainer on their own PC (all acceptance checks passed).
> This package was installed fresh in an isolated test folder (real downloads, paths with spaces
> and non-English letters, existing LUK.GG core detected). The installer is unchanged since alpha.6,
> where missing-core handling, update over an install, failure handling and uninstall were also
> validated. **Testing on an independent PC is still pending.** Please run
> [the checklist](../studio/TESTER_CHECKLIST.md) and report the result.

## Download

| File | SHA-256 |
|---|---|
| `LUK.GG-Studio-0.1.0-alpha.7.zip` (583,508 bytes) | `8beab2c12d2e5776398244d42bb6f2629ce1213bcc8cba648ffea3384b12adab` |

## Install

1. Install the official [LUK.GG mods](https://github.com/luk-gg/azur-promilia-jp-mods) first, and
   start the official launcher once.
2. Download the ZIP and check it with `Get-FileHash .\LUK.GG-Studio-0.1.0-alpha.7.zip`. Right-click
   it › Properties › Unblock, then extract it.
3. Close the game and the official launcher, open PowerShell in the extracted folder and run:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\studio\setup.ps1 -InstallRoot "$env:LOCALAPPDATA\Programs\LUK.GG Studio" -DownloadRoot "$env:TEMP\LUK.GG Studio setup"
   ```
4. Start `LUK.GG.exe` and open **About › Setup check**. Full guide: `studio/TESTERS.md`.

## What's new

**alpha.7**
- Studio no longer ships data derived from game meshes. The original game weights used by Blender's
  proportion preview are read from your own game when an outfit is prepared, and refreshed after a
  game update. They were checked to be identical to the earlier shipped data.
- A missing or outdated record no longer stops the editor.
- The optional Anais 016 *Fill missing waist* surface is no longer offered. An edit that already
  uses it keeps it.
- The first Prepare after installing rebuilds each saved edit once.

**alpha.6 (included)**
- The **in-game Wiki shortcut can be changed and turned off again**. A running Wiki window is no
  longer mistaken for the official launcher.
- Setup fixes: it checked a wrong folder for the official LUK.GG mods, now downloads faster with
  TLS 1.2, reports failed downloads and checksum errors clearly, and checks free space.

**Earlier alphas (included):**
- Characters (EDIT / OUTFIT / REPLACE), and Play with Prepare/Start and automatic restoration.
- Metadata-driven settings for every installed LUK.GG module, and the official signed update check.
- Bug reports, Setup check, and protection of the official core's backups.

## Known limitations

- **Wiki started from Studio:** in games started from Studio, the Wiki overlay usually does not open.
  The official launcher program that runs it requires administrator rights, and Studio starts it
  with normal rights. The Wiki works in games started from the official launcher. Configuring the
  shortcut in Studio works.
- **Batch B (planned):** gameplay animations of replacements are not retargeted, so poses, blocking
  and weapons can look wrong. An edited donor also changes the donor's own outfit. Some rigs still
  deform (Tushan animation, Anais 056 face).
- **Batch C (planned):** dorm interactions, per-replacement voice and Attunement artwork are not
  supported. Pajama replacements change the appearance only.
- No XXMI or native INI mods. Studio does not update itself: install a newer release over the old one.

## Source and package

- **Source:** tag `v0.1.0-alpha.7`. The package's `studio/` folder is built from this repository's
  `studio/` folder, file for file.
- **Package-only files:** `README-FIRST.txt` and `SHA256SUMS.txt`.
- **Same code as tested:** the Studio code (`studio/app`, `studio/editor-overlay`, `studio/setup.ps1`,
  `studio/build.ps1`) is byte-identical to the build the maintainer installed and accepted.
- **Public-repository differences:** compared with the maintainer's development tree, this
  repository uses a generic stand-in module in two tests, skips two tests that need maintainer-only
  switch scripts, and points the source README at `docs/DEVELOPMENT.md`.

## Licensing

- Studio's own code: MIT, Copyright (c) 2026 LUK.GG.
- The AP Mod Launcher tools keep their MIT notice.
- Blender, Python, the Python packages and Node.js are downloaded by setup from their publishers and
  keep their licenses.
- No game files or game-derived binaries are included. See `THIRD-PARTY-NOTICES.md`.
