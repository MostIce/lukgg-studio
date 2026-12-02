# LUK.GG Studio · private alpha tester guide (0.1.0-alpha.7)

LUK.GG Studio is an **unofficial** companion app for Azur Promilia (JP). It lets you edit characters in
Blender, replace outfits with other outfits or characters, and start the game with those changes.
It works **with** the official LUK.GG mods (English translation, camera options, in-game Wiki) and
does not replace them or the official game launcher.

> **Risks.** Modifying game files can break the game until it is repaired, and may be against the
> game's terms of service. Use an account you are willing to risk. Studio never touches login,
> accounts, network traffic or anti-cheat, and restores its changes after the game closes, but no
> guarantee is given. This is alpha software. Please don't share the package or your edits publicly.

## 1. Prerequisites

- Windows 10 or 11, **64-bit**, with .NET Framework 4.x (included with Windows).
- About **6 GB free** on the drive you install Studio to (editor runtime plus first builds), and an
  internet connection during setup.
- **Azur Promilia JP** installed through the official game launcher and started at least once.
- The **official LUK.GG mods** (core 0.5.0 or newer), installed with the official
  `windows-install-azuprojp-mods.bat` from https://github.com/luk-gg/azur-promilia-jp-mods. Start the
  official launcher once afterwards and let it finish.

You do **not** need to install Python, Blender or Node yourself. Setup downloads the exact pinned
versions (checked by SHA-256) and keeps them inside Studio's folder.

## 2. Download and install

1. Download `LUK.GG-Studio-0.1.0-alpha.7.zip` and its `.sha256` file (from the release page, or as
   sent to you). Check the ZIP:
   ```powershell
   Get-FileHash .\LUK.GG-Studio-0.1.0-alpha.7.zip -Algorithm SHA256
   ```
   The hash must equal the one in the `.sha256` file.
2. Right-click the ZIP › **Properties** › tick **Unblock** › OK (Windows otherwise blocks the setup
   script that came from the internet). Then extract it, for example to
   `Downloads\LUK.GG Studio 0.1.0-alpha.7`.
3. Close the game and the official launcher.
4. Open **Windows PowerShell** in the extracted folder (Shift + right-click › *Open PowerShell window
   here*, or `cd` to it) and run:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\studio\setup.ps1 -InstallRoot "$env:LOCALAPPDATA\Programs\LUK.GG Studio" -DownloadRoot "$env:TEMP\LUK.GG Studio setup"
   ```
   `-ExecutionPolicy Bypass` applies to this one command only. Any install folder works (another
   drive is fine), but **not** inside the extracted folder. Setup takes a while: it downloads about
   0.5 GB (editor runtime and Node; about 1.1 GB once installed), verifies them, builds `LUK.GG.exe`
   on your PC and checks it.
   It ends with `LUK.GG is ready at …`. It never starts the game, never runs the LUK.GG installer and
   never changes the official launcher, your LUK.GG settings or its backups.
5. Start `LUK.GG.exe` in the install folder (pin it to Start or create a shortcut yourself; setup
   creates none). You can delete the extracted folder and the ZIP afterwards.

**Updating to a newer alpha:** extract the new ZIP and run the same command with the same
`-InstallRoot`. Your edits, presets, choices and caches are kept; program files that change are
backed up to `data\update-backups` first.

## 3. First run

1. Open **About › Setup check**. Expected:
   - ✓ Azur Promilia JP found
   - ✓ LUK.GG core 0.5.x (official)
   - ✓ Official launcher integration
   - ✓ In-game Wiki available (only once the Wiki is turned on in the official launcher's Mods window)
2. The first start reads the game's catalog and creates outfit and portrait pictures **from your own
   game files**. This runs in the background and can take several minutes; pictures fill in as they
   are ready. Nothing from the game is downloaded or included in the package.

## 4. Editing characters and replacements

- **Characters:** pick a character and outfit.
  - *EDIT* opens that outfit in Blender. Shape it, then **save in Blender** to keep the edit. Studio
    shows *Loading character changes…* until the saved edit is published.
  - *OUTFIT* chooses which of the character's outfit slots (gameplay, pajamas, donor-only variants)
    you are looking at.
  - *REPLACE* shows another outfit or another character in that slot. Skills, stats, voice and story
    stay with the original character.
- Choices are saved automatically. An edit or replacement can be switched off in Play without
  deleting it.

## 5. Prepare and Start

1. **Play:** switch on the characters and outfits you want.
2. **Prepare** builds what changed. The first Prepare after installing builds each edit and can take
   several minutes; later Prepares reuse the results.
3. **Start game** applies the prepared files and starts the game.
4. **Normal exit and restoration:** quit the game normally. Studio then restores every game file it
   changed and shows **Character changes restored**. This also happens when *Close Studio after start*
   is on (a small background watcher does it); reopen Studio to confirm the message.
   Wait for it before opening the official launcher.

## 6. Shared LUK.GG settings

Game settings (gear icon on Play):
- **General:** LUK.GG core version, *Check for updates* (compares with the signed official release;
  only the official launcher installs updates), *Auto-update official mods*, *Open mods folder*,
  *Close Studio after start*.
- **Game language** and **Graphics:** camera fading, enhanced camera angles, and the settings of
  **every installed LUK.GG module**, read from that module's own description. Modules you install
  yourself into the LUK.GG mods folder appear here without a Studio update.
- **Tools:** in-game Wiki shortcut, *Open official launcher*.

These settings are **shared with the official launcher** (one LUK.GG installation). Studio changes
only the value you change, and refuses to save while the official launcher is open. Prepare applies
them; Start asks for a Prepare after a setting changed.

## 7. In-game Wiki

- Choose the shortcut in Game settings › Tools (or *None* to turn it off). The Wiki opens over the
  game in **windowed or borderless** mode only, not over exclusive fullscreen.
- **Known limitation (alpha.6 and alpha.7):** in games started **from Studio**, the Wiki normally does **not**
  open. The Wiki runs inside the official launcher's program, which Windows starts only with
  administrator rights, and Studio starts it with normal rights. Studio's activity log then shows
  *The in-game Wiki was not started: … requires elevation*. The Wiki works in games started from the
  official launcher. Do not open the official launcher while a Studio game is running to get it.

## 8. One program at a time

- **Don't open the official launcher while a game started from Studio is running**, and close it
  before Prepare, Start or Restore.
- Let the official launcher update the game or the LUK.GG mods only after Studio shows
  *Character changes restored*. If the game patches itself while running from Studio, exit, let the
  official launcher finish, then Prepare again.

## 9. When something goes wrong

- **"Recovery needed" on Play:** your choices are kept. Close the game and the official launcher,
  then use **Restore game files** (Play toolbar). If an official LUK.GG original is reported damaged,
  use the game's resource check (Settings › Other › Resource Integrity) or the official launcher's
  Full Repair, then reopen Studio. Send a bug report first if you can.
- **Setup: "running scripts is disabled on this system":** use the exact command in step 2.4.
- **Setup: "Download failed" or "Checksum mismatch":** check your connection and run setup again;
  it resumes. Report a checksum mismatch that repeats.
- **Setup: "Windows .NET Framework C# compiler is required":** enable .NET Framework 4.8 in
  *Windows Features* and run setup again.
- **Setup warns that the official LUK.GG mods were not found:** install them (section 1) and start
  the official launcher once; Studio's Setup check then shows ✓.
- **Setup check ✗ "Azur Promilia JP not found":** start the official game launcher once, then reopen Studio.
- **The official launcher lost its Mods button** (for example after a launcher update): run the
  official `windows-install-azuprojp-mods.bat` again. Studio keeps working without it.
- **Studio says it is already open:** it is running in the background; use its taskbar window.

## 10. Reporting bugs

Use **About › Report a bug**, or **Report bug** in an error message:

1. Choose a category and describe what happened, what you expected and how to repeat it.
2. *Copy summary* gives a short Markdown text for a chat message.
3. *Save diagnostic ZIP* writes a report into `data\diagnostics\exports` in the install folder and
   shows it in Explorer. Open and review it, then send it **privately** to the person who gave you
   Studio.

Reports contain Studio/game/core versions, your character configuration (names of edits and
replacements), a game-file recovery summary and recent logs. Your Windows user name, computer name,
private paths, e-mail addresses and tokens are removed. They never contain game files, backups,
extracted pictures or your Blender projects. Nothing is uploaded automatically.

## 11. Known limitations

- **Wiki in Studio-started games** does not open (section 7).
- An edited donor also changes the donor character's own outfit in game (they share game files);
  separate donor copies are planned (Batch B).
- Replacements keep the original character's skills, but gameplay animations are not retargeted yet:
  poses, blocking and weapons can look wrong (Batch B).
- Some rigs still show proportion or deformation problems (Tushan animation, Anais 056 face) (Batch B).
- Dorm interactions, per-replacement voice and Attunement artwork are not supported yet (Batch C).
  Pajama replacements change the appearance only.
- Standard pajamas and a few extra appearances use a Studio symbol: the game has no icon for them.
- Edited previews are static renders; in-game lighting differs.
- The optional Anais 016 *Fill missing waist* surface is no longer offered (alpha.7).
- Prepare cannot be cancelled (closing Studio abandons it safely).
- Running Studio and the official launcher at the same time is not supported for game-file changes.
- XXMI and native (INI/buffer) mods are not supported.
- Studio does not update itself; new alphas come as a new ZIP (see *Updating* above).

## 12. Uninstalling

1. Make sure Play does **not** show *Recovery needed* (restore first) and that the last session
   ended with *Character changes restored*. Close the game, the official launcher, Studio and Blender.
2. Optional: keep your work by copying `Components\Editor\workspace` (edits, Blender projects,
   presets) from the install folder.
3. Delete the install folder (for example `%LOCALAPPDATA%\Programs\LUK.GG Studio`), the small
   `%LOCALAPPDATA%\LUK.GG Studio` folder (the record the official launcher's Studio button would
   read) and, if it is still there, the setup download folder (`%TEMP%\LUK.GG Studio setup`).
4. The official LUK.GG mods, their settings and backups stay installed and keep working. Settings
   you changed in Studio (Wiki shortcut, module values) stay in them. Remove the official mods only
   with the official `windows-remove-azuprojp-mods.bat`, if you want to.
