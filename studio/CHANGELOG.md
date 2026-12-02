# LUK.GG changelog

## 0.1.0-alpha.7 - 2026-12-01 (accepted; internal 1.12, Windows build 1.12.0.0)

Distribution clean-up: Studio no longer ships data derived from game meshes.

- **The proportion preview's original game weights are read from your own game.** Blender's proportion preview restores the original skin weights of some meshes (heads, eyes, eyebrows, ears) that the character export leaves unskinned. These weights used to ship as a data file extracted from the developer's client. Studio now reads the same records from your game when it prepares an outfit, into `workspace\launcher\preview-bindings.npz`, and refreshes them after a game update. Outfits prepared by an earlier version get theirs the next time you open them in the editor. The covered meshes are exactly the earlier set, and the read weights are identical to the old file (checked against the game: 68 of 68 meshes; a prepared outfit's Blender file is identical).
- A mesh without a record now simply stays as exported in the preview instead of stopping the editor, and stale records after a game update can no longer stop it either.
- Several Studio processes preparing characters at once no longer overwrite each other's records, a damaged records file is simply rebuilt, and the editor picks up records written while it is open.
- **The optional Anais 016 "Fill missing waist" surface is no longer included** (its measured shape is derived from the game mesh), so a new fill can't be created and the option is hidden. An edit that already has the fill keeps it, also when you save it again, and its builds are unchanged.
- Prepared edits rebuild once (the editor's data folder changed); builds are otherwise unchanged.

## 0.1.0-alpha.6 - 2026-12-01 (accepted; internal 1.11, Windows build 1.11.0.0)

Maintenance release.

- **The in-game Wiki shortcut can be changed and turned off again.** In 0.1.0-alpha.4 and alpha.5, every change of *In-game Wiki shortcut* (Game settings › Tools) failed with "cannot access local variable 'folder'". An edit had left a line of the save routine behind an error check, so it never ran. The save now uses the same request handling as Studio's other LUK.GG settings, and the new tests run the real save end to end.
- **A running in-game Wiki is no longer mistaken for the official launcher.** The Wiki window runs the launcher's program. Studio now tells them apart, so an open Wiki no longer blocks shortcut changes, Prepare or Restore.
- A failed shortcut save now shows the shortcut that is really saved instead of the one you tried.
- Changing the shortcut is refused while the official launcher is open (it keeps its own copy of the LUK.GG settings and would write it back). A damaged shared settings file is never replaced; the save is refused and nothing changes.
- The builder is unchanged: prepared edits and builds stay valid.

### Private-alpha packaging corrections (2026-12-01, pending approval; not installed)

- **Setup looked for the official LUK.GG mods in a wrong folder** and always warned that they were missing (a control character had replaced `\a` in `luk-mods\azur-promilia-jp`). It now checks the official installer's folder.
- Setup downloads without Windows PowerShell's slow progress bar, enables TLS 1.2 on older Windows 10, reports a failed download or checksum clearly, refuses an install folder inside the extracted package, and checks 64-bit Windows and free space (about 6 GB) first.
- A missing official core now says to install the official LUK.GG mods (the old message mentioned a private core that setup no longer provides).
- The optional SciPy build accelerator no longer names a folder on the developer's PC; without it the exact fallback is used, as on every other PC. This file is a builder input, so existing prepared builds rebuild once.
- Tester guide and independent-PC checklist updated; package built from an allowlist (no private records, data, caches or game files).

## 0.1.0-alpha.5 - 2026-12-01 (accepted; internal 1.10, Windows build 1.10.0.0)

Refinement of alpha.4 for the private alpha.

- **Play cards say more with less text.** A card's header shows counts ("2 replacements", "1 saved edit · 1 replacement"), and the full detail is in its tooltip. Each row shows the outfit's icon and name and a short kind ("Alternate outfit"), then an arrow and the replacement's own icon (the donor outfit's icon, else the donor's portrait) and name, with Original/Edited below it. Outfit numbers and gameplay labels moved into tooltips. Long names wrap instead of being cut. With few characters, cards use their full width. The page summary reads "3 characters · 4 changes on".
- **All LUK.GG module settings in Studio.** Game settings shows every installed LUK.GG module's settings from its own description (sliders, switches, lists), with its labels, ranges, steps and notes. New modules appear without a Studio update. This includes locally installed modules that are not part of the official release. These settings are shared with the official launcher: Studio changes only the value you change and keeps everything else. Prepare applies them. They were already included in Studio's builds; only the controls were missing.
- **Game settings is organised** into General (LUK.GG core version, *Check for updates*, *Auto-update official mods*, *Open mods folder*, Close Studio after start), Game language, Graphics and Tools (in-game Wiki shortcut, *Open official launcher*).
- **Updates stay official.** *Check for updates* compares your installation with the signed LUK.GG release and downloads nothing; the official launcher installs updates. *Open official launcher* opens it with normal user rights, and only while Studio has no changes in the game files.
- After a shared setting changes (in Studio or in the official launcher), Start asks for a Prepare first.
- The builder is unchanged: existing prepared edits stay valid.


## 0.1.0-alpha.4 - 2026-12-01 (candidate; internal 1.9, Windows build 1.9.0.0)

Private alpha readiness.

- **The official LUK.GG backups are protected while Studio's changes are in the game.** If the official launcher was opened during a Studio session, the LUK.GG core could take Studio's temporary game files for the game's originals and save them over its own backup. Afterwards both the launcher ("The saved original of … is missing or damaged") and Studio stopped working. Studio now checks and copies the core's saved originals before it changes game files, and makes them read-only for the session, so the core cannot replace them. After the game closes and Studio's files are restored, Studio checks them again, and puts back an original only if the core still records exactly that original. Studio never starts on top of an original that does not verify.
- **A repair-needed state instead of an empty Play page.** If a game file or an official original needs repair, your characters and choices stay visible, Prepare and Start are locked, and Studio says why and how to repair it. Your choices are never removed because the game data is unreadable.
- **Play rows name each outfit exactly.** Each row shows the target outfit's own icon and name, its slot (for example *Gameplay 018 · Default outfit*), the replacement donor with Original/Edited below it, then the switch and ⋯ on the right. A saved edit has its own row (*Saved edit*), even when the same outfit also has a replacement. Narrow cards move the donor to a second line. The small full-body thumbnails are gone from Play (previews are unchanged elsewhere).
- **Characters footer:** long outfit and replacement descriptions wrap instead of being cut off.
- **Starborn artwork:** both Starborn have their own in-game portraits and outfit icons (from the game's player-outfit and profile tables). Standard pajamas still use Studio's symbol: the game has no icon for them.
- **Game settings:** *Enhanced camera angles* and *Entity render distance* (0–250 m, with the LUK.GG performance note) join *No camera fade*. They use the LUK.GG camera and mob-distance modules and are applied by Prepare. Values you never change in Studio keep what the official launcher saved.
- **In-game Wiki:** choose the shortcut (None, Alt+W, Ctrl+Shift+F, F10) in Game settings. When the game starts from Studio, the official LUK.GG Wiki window starts too. It works in windowed or borderless mode, stays open after Studio closes, and closes with the game.
- **Report a bug** (About) and **Report bug / Copy error** on failures: describe the problem, then copy a Markdown summary or save a diagnostic ZIP to send by hand. Reports contain versions, your character configuration, a recovery summary and recent logs, with your user name and private paths removed. They never contain game files, backups, artwork or Blender projects. Nothing is uploaded.
- **About › Setup check** shows whether the game, the LUK.GG core, the official launcher integration and the Wiki were found, with the official repair route.
- Opening Studio again brings the open window to the front. Studio records where it is installed so the official launcher can offer a *Studio* button (a separate proposal to the LUK.GG project).
- The builder is unchanged: existing prepared edits stay valid.

## 0.1.0-alpha.3 - 2026-12-01 (candidate; internal 1.8, Windows build 1.8.0.0)

Batch D final UI, artwork and previews.

- **Edited looks are shown as they are.** Characters, Replace and Play show a saved edit's own front and back render: the saved shape, height, proportions and removed pieces, with the game's own materials. Renders refresh after each Blender save and are shared by every replacement that uses the same donor. A reset edit goes back to its original picture. Until a render is ready, Studio says so (or why it is unavailable) instead of showing the original. Renders wait while the game runs. They never change projects or game builds and don't need Prepare.
- **In-game artwork.** Character portraits, gameplay outfit icons and pajama icons come from the game itself, matched through the game's own tables: in the character list, the OUTFIT menu, Replace and Play. Default pajamas and outfits without a game icon show one consistent Studio symbol. Pictures are cached locally and refreshed only when the game changes them.
- **Switches react only to the switch.** Clicking beside a switch, on its label, or near the ⋯ menu no longer toggles it. The keyboard (Space) still does.
- **Play is a compact grid.** Character cards sit in one to four columns depending on the window width, collapsed by default, with portraits, short summaries, outfit icons and small appearance thumbnails. Prepare, Start game, Restore and Game settings are in a toolbar along the bottom that stays visible while scrolling.
- **Replacing with characters whose UI animations differ no longer fails.** Luruka 005 → Lan Xiangzi 053 stopped Prepare with "Outfit asset types do not match: …timeline_UIDToE.playable". A character's UI timelines contain the animation clips they recorded, and two characters rarely record the same number. The donor's timeline is now used whole with its own clips (and Prepare's log says so). This affected 929 of 3,104 possible cross-character combinations; all of them are now buildable. Other asset types keep the strict check, and errors now name the character, outfit, donor and asset role.
- A failed Prepare no longer leaves a half-built folder behind; game files and the last prepared build were never changed by a failure.
- The builder changed (UI timelines), so the first Prepare rebuilds each selected edit and replacement once (several minutes for new builds); later Prepares reuse them.

## 0.1.0-alpha.2 - 2026-12-01 (candidate; internal 1.7, Windows build 1.7.0.0)

Batch D corrections.

- **Switches no longer turn themselves off.** In 0.1.0-alpha.1, saving your choices ran from the program folder, where the library looked empty, so every switch you turned on went off again about a second later (and Prepare could start with nothing selected). Choices are now checked against the real library. A choice is only removed when its entry is really gone, and Studio says which one. Background refreshes never undo a newer choice.
- **Donor edits are separate from a character's own changes.** A replacement now chooses its donor's *Original* or *Edited* look. With *Edited*, the donor's saved edit is built for the replacement without switching on that edit for the donor character, and Play lists only the characters you set up (for example Abby, not Chiyo). Several replacements can share one edited donor. Changing that edit rebuilds all of them. Removing a replacement leaves the donor's edit untouched. The donor's own outfit uses the same game files, so it also shows the edit in the game while a replacement uses it. Mixed choices that the shared files cannot show are explained before Prepare.
- **Existing choices keep their meaning.** A replacement whose donor edit was switched on uses the edited look; otherwise the original. Nothing is removed from your choices. If a donor edit is on for its own character and also used by a replacement, Play notes it so you can switch the direct use off.
- **Replace with another character works again.** The 0.1.0-alpha.1 Replace dialog only offered the same character. It now has *Same character* and *Other character* (searchable), a preview, and the Original/Edited choice. The dialog's text is readable in every state.
- **Simpler Characters and Play pages.** Icons on navigation and actions. The large technical side panel is replaced by a status tag, an *In game* switch, details under ⓘ and less common actions under ⋯. Play has compact cards, short summaries, a clear count of what is on, and a short reason when Start is unavailable. Language and camera options are under *Game settings*. Menus, tooltips and scrollbars match the dark theme.
- **Studio's original belly controls are back** (Size, Height, Width, Sag, Fat fold, Fold height, with their original shape). The 0.9.17 belly controls (Softness, Apron, Crease, Navel, Fold height) are no longer shown. Their values stay in your edits and presets, unused. An edit made with the 1.4 belly keeps it until you move a belly control (Ctrl+Z undoes the switch). Presets apply to the original belly. The chest, butt, waist, hip, thigh, head, neck and reset controls are unchanged.
- **Overall fullness moves clothes with the body.** It now grows or shrinks around the skeleton with one direction and amount for every layer at a spot, instead of each mesh moving along its own surface direction (which pushed skin, clothes and thin cloth apart or into each other). Opening an edit does not reshape it; the new fullness applies the next time a slider moves.
- The builder is unchanged, so existing prepared edits stay valid.

## 0.1.0-alpha.1 - 2026-11-30 (candidate; internal 1.6, Windows build 1.6.0.0)

Studio now uses Semantic Versioning. 0.1.0-alpha.1 is the first public-facing number and follows internal 1.5; the Windows build number keeps increasing (1.6.0.0), so nothing treats it as a downgrade.

- **Smoother hips, pelvis, belly and front thighs (shape engine 3 regression fix).** Since 1.4, Hip width, Waist, Thighs, leg, arm and ribcage changes were also averaged on the layered-clothing grid and moved accessories, which made them 2–4 times rougher and blocky. They are now smoothed exactly as in 1.3; the new chest and belly shaping keeps its layering. Opening an edit never reshapes it; the fix applies the next time a slider moves.
- **Belly and breast controls explain themselves.** Belly Softness, Apron, Crease, Navel and Fold height shape a grown belly and are greyed (still editable) until Size is above 1; Width, Height and Sag also act on a smaller belly or the Roll. Breast Depth and Roundness are greyed until the breast changes.
- **New editor controls:** Head width and Head depth (on top of Head size; face, eyes, hair and accessories follow), a reset beside Height and beside every proportion, *Reset height too*, Neck thickness and Neck width, and Overall fullness. Clothes and Accessories are one section; the preview-only "Hide skirt" toggle is gone.
- **Characters page** replaces Workshop and Outfits: one preview with EDIT, OUTFIT and REPLACE; gameplay outfits, pajamas and donor-only variants are listed separately; the effective look, donor and saved-edit state are shown.
- **Play page:** one entry per character with a master switch that keeps individual choices; choices are saved automatically. Selection profiles are gone (existing profile files are kept).
- **Classification:** Minamoto Chiyo 012 and Shalle 090 are alternate gameplay outfits. The client has no wardrobe row for them, but they have the battle data every gameplay outfit has and no pajama has.
- **Removed:** the Mods tab, native (INI/buffer) mod loading, the native loader download and NativeHost, capture tools, native shape export, and `.azmod` import/export. Files from earlier versions are kept and not loaded.
- **Core 0.5 support:** the bridge understands the core's new `camera` module (the camera-fade toggle maps to its "Disable fading" option) and leaves out the retired camera-fade and window-only mods exactly as the 0.5 launcher does.
- **Build cache:** the builder changed (proportions), so the first Prepare rebuilds each selected edit once.

## 1.5 - 2026-11-30 (RC1, multi-outfit configurations and preset deletion)

- **Several outfits of one character can be replaced at the same time.** Each outfit slot takes its own replacement: every gameplay outfit and every pajama set, for example Tushan Xiaoyu's 006 and 018 outfits and both of her pajama sets.
  - **Combining:** enabling a replacement only switches off another replacement of the same slot, or an edit of the outfit it replaces. Other slots stay as they are.
  - **Unchanged:** every slot still has its own saved edit (one Blender project per character and outfit).
  - **Shared donors:** several slots can use the same donor appearance, including the donor's saved edit.
  - **Labels:** replacements in Play now say whether they replace a gameplay outfit, pajamas or a model variant.
- **Conflicts are refused by name before anything is built:**
  - two replacements of one slot;
  - an edit and a replacement of the same slot (the replacement would hide the edit);
  - chained or swapped replacements (a replaced outfit used as another replacement's donor).
- **Shared character artwork:** portraits and UI animations used by all of a character's outfits follow one replaced slot. The default outfit wins, then wardrobe outfits, then pajamas; Prepare's log says which.
- **Fix:** when two replacements added entries to the same donor file, the second could drop the first. Studio now keeps both. This only happens with several replacements, so existing single replacements build exactly as before.
- **Delete saved presets in the Blender editor.** **Delete** sits beside **Apply** and asks for confirmation with the preset's name.
  - The preset moves to the presets folder's `.deleted` folder, so it can be restored.
  - The character, its sliders, the saved edit and the build cache do not change, and nothing needs preparing.
  - Built-in or read-only presets cannot be deleted. A damaged preset file can be.
  - If another editor window changes or deletes that preset before you confirm, nothing is deleted.
- **Rolling back to 1.4:** the rollback preflight names the current selection and any saved profiles that enable several replacements of one character. 1.4 prepares only one replacement per character; nothing is changed.
- **Classification audit:** every appearance's role (gameplay outfit, pajamas or donor-only model variant) was verified against the game's wardrobe and dorm tables. The 57 references are unchanged.
- **Build cache:** the outfit-replacement code is part of the builder, so the first Prepare after installing rebuilds once. That covers character edits, their adjusted animation clips and replacement files: about 75 s for Shal 090 with both current replacements, against 17 s for a reused build afterwards. The game files it produces are byte-identical to 1.4's for the same selection.

## 1.4 - 2026-11-30 (RC1, shape engine 3)

- **New body shaping from AP Mod Launcher 0.9.17, inside Studio's own editor.**
  - **Breasts:** new Softness, Roundness, Fullness and Spread controls; Shape is now called Depth. Size goes to 2.2, and the new **Larger** toggle beside it goes to 4 (type up to 6).
  - **Layered shaping:** skin, bra, trims, frames and jewellery on the chest move together, so the trim no longer cracks away and skin no longer shows between the cups. Heavy breasts hang slightly apart; the cleavage stays closed.
  - **Belly:** a new shape whose mass sits low and hangs over the fold, with Softness, Apron, Crease, Navel and Fold height. The old fat fold is now called Roll (with Roll height) and works as before. Size goes to 4 (type up to 6).
  - **Accessories ride on the body:** belts, ropes, bags and buckles follow the belly and hips instead of being swallowed by them.
  - **Butt:** a new **Upper** control moves the volume up into a high shelf or down into a heavy, low butt. Studio's own butt shape is kept: it still stops at the gluteal fold and does not grow the thigh.
  - **Wider ranges:** Hip width and Thighs up to 2, Waist 0.6 to 1.6, Belly width up to 2. Most sliders can be typed beyond their drag range.
  - **Bust jiggle:** a new jiggle zone for the chest, on top of the game's own chest physics, with its own settings and Impact reach. It is off until you switch it on.
- **Your saved edits and presets keep their shape.** Opening and saving an edit made before 1.4 changes nothing, so it needs no rebuild.
  - Its breast and belly shapes stay as they were until you move one of their sliders. Moving an unrelated slider, such as Arms, reshapes only that part.
  - A note in the editor says which parts are kept. **Use the new shapes** switches them over at once, and Ctrl+Z undoes it.
  - Presets saved before 1.4 apply with their original look. New presets remember which shapes they were made with.
  - Values from older presets and editors that had to be renamed, limited or skipped are listed when you apply the preset; nothing is dropped silently.
- **Editor:**
  - Every slider has its own reset button, and every section starts collapsed.
  - **Reset body shape** sits next to the presets. It resets the body only; height, proportions, skirt length, outfit toggles, jiggle and saved presets stay.
  - The editor separates body shape, rig (height and proportions), and Jiggle and physics.
  - Breast controls are hidden on outfits that cannot shape the chest.
- **Rolling back to 1.3 protects edits that use the new shapes.** 1.3 would recompute them with its older shapes when they are opened, so the rollback names them and stops. With `rollback-1.4.ps1 -KeepEngine3Edits`, it first keeps verified copies of them in the switch backup. Edits whose shapes are all from before 1.4 open in 1.3 unchanged.
- No builder change: existing build and animation caches stay valid. A changed edit rebuilds as before.

## 1.3 - 2026-11-30 (RC1, maintenance)

- **Saving in Blender now locks Studio until the change is loaded.** As soon as Blender starts saving a character edit, Studio shows "Loading character changes…" and blocks its controls. It unlocks only after the saved project and export are verified and published and the library has been refreshed.
- **Prepare and Start wait for a save in progress** (up to five minutes) and then use the newly saved edit. If the save is still not finished, they refuse with a clear message instead of using the previous version. This is enforced by the backend, not only by the disabled buttons.
- If a save fails while Blender closes, Studio reports it and names the kept copy of your Blender work. A save left behind by a crashed Blender never blocks Studio.
- **The game now starts without `LUK.GG.NativeHost.exe`.** Microsoft Defender flagged that launcher on this PC. Studio now opens `AzurPromiliaJP.exe` the standard Windows way, with the official launcher's own parameters. It reports the game as running only once the game process appears, and still restores your files after the game exits.
- **Native mod loading is temporarily disabled:** the "Load native mods" toggle and native capture preparation are hidden, and saved native choices are kept but never loaded. Native packages, capture mappings and exports are kept.
- Installing 1.3 moves 1.2's NativeHost into the switch backup without reading it; rolling back moves it back first.
- Restoration after the game exits retries for up to two minutes while game files are still in use.
- No builder change: existing build caches stay valid.

## 1.2 - 2026-11-30 (RC1)

- **Faster saves that change only geometry.** Animation clips adjusted for a character's height and proportions are kept and reused while the height, proportions, rig, game files and builder are unchanged. Measured in isolated copies: a geometry-only Chiyo 012 edit builds in 19.6 s instead of 36.4 s, Shalle 090 in 22.8 s instead of 35.2 s, and a four-edit selection in 85 s instead of 114 s. Output is byte-identical to 1.1.
  - The reuse is checked against the clip's exact original game bytes, every scale factor, the game's bundle key and the builder version; anything missing, changed or damaged is rebuilt normally. A bundle that another change touches is never reused.
  - Clip paths that have no installed asset are remembered, so they are not re-read on every build.
  - The animation index now also proves how each clip was reached (inside its own bundle, or through the catalog's CAB table). Index rows written by 1.1 are rescanned once.
  - The Python, UnityPy, LZ4 and NumPy versions are part of the builder identity, so a runtime change rebuilds caches.
  - The cache lives in `workspace/cache/animation-clips` (measured: 148 MB for Chiyo 012 and 68 MB for Shalle 090 per height/proportion setting; the last three settings per character are kept, at most 3 GB in total). Deleting it is safe.
- **Faster original-file lookups during a game session:** 59 ms to under 0.5 ms per read while a recovery journal exists, still re-checked against the journal's exact contents on every read.
- **Prepare timing in the activity log:** each Prepare logs its steps and the service start-up time; a slow library refresh is logged too.
- The builder changed, so the first Prepare after installing 1.2 rebuilds each selected edit once.

## 1.1 - 2026-11-30 (RC1)

- **One saved character edit per outfit.** Opening an outfit that already has a saved edit now continues that edit (its geometry, sliders, physics, garment and proportion settings) instead of starting a new copy such as `minamoto_chiyo_012_2`. Saving updates the same edit every time; different outfits stay independent.
  - Blender works on a copy. Closing without saving, or a save that fails or is interrupted, keeps the last saved edit: the Blender project and the exported edit are published together through a journal, and an interrupted save is completed (or both previous files are put back) before Studio reads the library again. A working copy holding unsaved work is kept in `edits/.unsaved-kept` instead of being overwritten.
  - A save waits while Prepare reads and builds the selected edits, and says so instead of changing files under a running build.
  - Replacing an imported edit (which has no Blender project) keeps the imported files in `edits/.replaced`.
  - Saving without changes that affect the game keeps the exported edit byte-identical, so the next Prepare reuses its build.
  - One Blender window per edit: Studio refuses to open an edit that is already open, and a save is refused if the edit was changed elsewhere (another window, an import or a reset) after it was opened.
- **Workshop:** the main button reads *Continue character edit* when the outfit has a saved edit, with a confirmed *Reset to original…*. *Saved edits* lists the outfits that have one.
- **Removed entries is gone.** Remove now asks for confirmation; switching an entry off in Play keeps it. Removed, replaced and superseded items are kept in Studio's internal archive (`data/removed`, unchanged layout) but are no longer listed.
- **Importing** a character edit for an outfit that already has one asks before replacing it; cancelling changes nothing.
- **Migration of earlier edits** (runs once, resumable, reversible): duplicate edits of one outfit are reduced to the one switched on in the current selection and profiles. If that is ambiguous, Studio asks which to keep and never picks by name, date or order. Superseded edits and Blender projects no library edit uses are moved to the internal archive. Settings and profiles are copied first.
- **Export:** an edit with height, rig proportions or added body-fill geometry now offers only the `.azmod` package up front, with the reason, instead of failing after the native ZIP was chosen. The native-shape restriction itself is unchanged.
- **Build diagnostics:** a Prepare that builds logs worker processes' CPU, threads and file reads plus other busy processes, to explain field build times.
- The builder and its cache identity are unchanged from 1.0, so existing build caches stay valid.

## 1.0 - 2026-11-30 (RC1)

- **Faster character-edit preparation.** Measured in isolated copies with the same inputs: a cold Chiyo 012 build takes 50 s instead of 103 s, and a modified edit 33 s instead of 61 s. The full four-edit selection builds cold in 126 s instead of 231 s, and an unchanged selection takes under 5 s. The output is byte-identical to 0.9 (413 of 413 bundles, and all 93 staged files).
- **Safer caches:** an edit cache is reused only if every game pack the build read is unchanged. A build fails rather than caching or installing output made from a file that changed while it ran. Outfit and character swaps also key on the client's unit table and path pool.
  - Studio updates that don't touch the builder no longer discard your edit, outfit and prepared-selection caches. Only the modules a build actually runs are part of the cache identity.
  - The animation index records each clip's exact bundle. A game update or catalog refresh rescans only the clips that changed, instead of all of them.
  - Animation clips are read, adjusted and re-encrypted on several processes, for independent single-character edits. If the process pool fails, the build continues in-process.
  - Mesh value transfer runs its exact reference computation on several threads.
  - Unchanged outfit swaps skip their alias pass.
- **Build progress in the activity log:** each phase with elapsed time and real counts, and a summary with CPU time, peak memory and power-throttling state. Build processes ask Windows not to throttle them.
- **AP Mod Launcher 0.9.17:** edits made with 0.9.17 that use the new bust jiggle zone now build. The 0.9.17 body-shape editor conflicts with Studio's own shape controls and is planned as a separate milestone (see UPSTREAM_INTEGRATION.md).

## 0.9 - 2026-11-30 (RC1, maintenance)

- Recover when the official client updates itself during a Studio session. When the client build changed, Restore, Prepare and the session watcher check every journaled file against the verified current client manifests before writing anything.
  - A file can be restored only when its backup is valid for the new build.
  - The recovery journal is then archived (never deleted) only if every file is accounted for: an original the new build still uses or no longer needs, current-build content, a file the new build removed, or a verified official-core build.
  - Archived journals keep all backups, their index and a retirement record.
- Old-build content where the new build needs newer data, unknown content, missing files the new client still needs, unreadable or mixed client manifests, a downgrade, an ambiguous session snapshot, or changes during the check all block recovery without writing, with a specific diagnostic.
- Sessions on an unchanged client build restore exactly as before.
- New recovery journals record the client build they started on.
- Add a verified 0.8-to-0.9 switch and rollback.

## 0.8 - 2026-11-30 (RC2)

- Add a verified 0.7-to-0.8 switch and resumable rollback. Back up the shared catalog and gallery so 0.7 can reuse its previews after rollback.
- Recover recognized catalog corruption from a verified replacement and keep the damaged database for diagnosis. Background resource reads wait for explicit journal recovery.
- Publish the asset catalog with a SQLite transaction and serialize incremental index writers. A failed refresh retains the previous valid catalog.
- Keep verified outfit previews through restarts, language and camera changes, and Studio game sessions. Resume incomplete pairs and reuse tracked render dependencies.
- Let Prepare take priority over background resource reads. Start follows the prepared selection, and Blender reference rendering can continue independently.
- Read English catalog labels from the existing core translation, with Japanese text or descriptive labels as fallback. Studio setup supplies a private core for clients without the launcher integration.
- Record 0.7 gameplay acceptance and defer cross-character gameplay animation, weapon presentation, Abby Attunement artwork and dorm fixes.

## 0.7 - 2026-11-29 (installed release candidate)

- Cross-character replacements with an exact game unit row now take the donor's whole native appearance set: prefab, animator name map, animation bake, collider, health-bar and camera framing. Skills, stats, movement, behavior and voice stay with the original character. The swap also pairs the donor's UI timelines (face/pose tracks) and keeps packed sprite identity.
- Replacements without an exact unit row (Starborn alternates 199001/199002) still use the older prefab alias. Prepare now says so in its log instead of presenting them as fully supported.
- The English/camera bridge uses the official launcher's own mod list. It works with the current `camera-fade` mod and the older `no-fade` mod, keeps a leftover `no-fade` switched off, and no longer forces a rebuild each time you switch between the launcher and LUK.GG.
- The bridge refuses an unsupported core, a broken required mod, a relative mod folder, or an Apply with no chosen game folder. It saves only its own settings, and only after a successful build.
- Restoring after a game session keeps the original file times, so the official core still sees its English/camera build as current.
- Setup: fixed fresh installs under Windows PowerShell 5.1, the native-runtime checksums, and first-run game-folder discovery. Install and download folders are now required, and the notices state that the native loader is GPLv3.

Verified offline and in isolated copies only. Height, face, hair/clothing motion, Attunement art and skills still need in-game acceptance.

## 0.6 - 2026-11-29

- Expanded replacement artwork to matching Attunement backgrounds, illustrations, numbered favor portraits, pixel frames and additional icon/gacha roles.
- Different-sized replacement artwork is fitted inside the original UI canvas instead of being skipped or stretched.
- Added the individual 0.1, 0.2 and 0.3 history below, reconstructed from the retained local source versions and project record.

Runtime height, facial animation and hair/clothing physics remain under investigation. Updated in-game artwork still needs visual acceptance.

## 0.5 - 2026-11-29

- Added an exact-outfit reference gallery with front and back views for all 57 complete appearances in the current client.
- References fit inside the card; titles and controls sit below the image. Model mode no longer substitutes a different outfit's illustration when a reference is missing.
- Added automatic, resumable reference preparation in a separate background worker for fresh installations. Unchanged verified images are reused.
- Added recoverable Remove actions for asset edits, outfit replacements and native mods. Removed entries can be restored; editable Blender projects stay intact.
- Enabled character replacements now reopen with the replacement character's wardrobe and current outfit. Updating its outfit replaces the same original outfit slot, preserving the previous library package in Removed entries.
- Added a side-by-side outfit comparison with pictures for the original and replacement looks, explicit Default labels, outfit thumbnails and wrapped library labels.
- Added this changelog and a shared release version for the program, About page and executable metadata.

Known issues being investigated: cross-character runtime height, facial animation, hair/clothing physics, and remaining Attunement artwork. These fixes are not part of 0.5. In-game acceptance of the new outfit update flow remains pending.

## 0.4 - 2026-11-29

- Expanded the character/outfit catalog and replaced internal names with names from client tables and the English translation.
- Added actual named pajama titles, cross-character appearance choices, and compatible portrait replacement roles.
- Kept GitHub publishing on hold for local testing.

## 0.3 - 2026-11-29

- Rebuilt the wardrobe from installed client tables: 24 characters and 57 complete appearances, with source-outfit selection and 88 directed same-character swaps.
- Added Pajamas and special-outfit discovery, canonical ownership of dorm model IDs, translated character/outfit labels and reverse outfit choices.
- Added ordinary model previews for rigs outside the morph editor, measured height metadata tied to the selected prefab, and native UNorm16 skin-weight preservation.

## 0.2 - 2026-11-29

- Integrated AP editing component 0.9.16 and its fresh-install hotfix into the independent LUK.GG desktop.
- Restored the custom region sliders, torso morphs, height/proportion controls and the measured Anais 016 waist repair.
- Added verified per-edit encrypted-bundle caching, shared-bundle handling, incremental indexing and versioned editor code alongside preserved projects/runtime files.
- Added complete same-character outfit replacement with compatible portrait assets.

## 0.1 - initial local test build

- Introduced the independent LUK.GG desktop with Workshop, Outfits, Mods, Play and About pages.
- Connected Blender editing, native-mod import/selection, capture preparation/indexing, profiles, the English translation and camera-fade options.
- Added preparation before launch and a detached session watcher so closing LUK.GG does not terminate the game.
- Local fixes to this early build added the dark game-themed interface, quieter status updates and outfit portrait support.

The early history above describes retained local builds; exact patch-level dates were not recorded for every early change.
