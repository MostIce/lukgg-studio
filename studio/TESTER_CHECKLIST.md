# Independent-PC acceptance checklist · LUK.GG Studio 0.1.0-alpha.7

For a Windows PC that has never had Studio installed. Note **pass / fail** and any message for each
step; for a failure, save a diagnostic ZIP (About › Report a bug) if Studio opens at all, and copy the
PowerShell window's text if setup failed. Follow [TESTERS.md](TESTERS.md) for the details.

**PC:** Windows version ___ · free space ___ GB · install folder ___ · LUK.GG core version ___

## Install

1. [ ] The ZIP's SHA-256 matches the `.sha256` file.
2. [ ] Official LUK.GG mods were already installed (or were installed now with the official BAT, and the
       official launcher was started once).
3. [ ] Setup (TESTERS.md step 2.4) finished with `LUK.GG is ready at …` and no red error.
       Time taken: ___ min.
4. [ ] Setup did **not** warn that the official LUK.GG mods were missing (if they are installed).
5. [ ] `LUK.GG.exe` starts; **About** shows `0.1.0-alpha.7`.
6. [ ] **About › Setup check:** game ✓, LUK.GG core ✓ (official), official launcher integration ✓,
       Wiki ✓ or "not available" (Wiki not yet turned on in the official launcher).
7. [ ] The official launcher still starts normally and still shows its LUK.GG **Mods** button and
       settings unchanged.

## First use

8. [ ] Characters list fills in; portraits and outfit pictures appear within several minutes.
9. [ ] *EDIT* on one outfit opens Blender; a small change saved in Blender appears in Studio.
10. [ ] *REPLACE* on another character's outfit with a donor works and shows in Play.
11. [ ] Game settings: a Graphics value and the Wiki shortcut can be changed (official launcher closed);
        the official launcher shows the same values afterwards.
12. [ ] **Prepare** completes (first build: ___ min).
13. [ ] **Start game**: the edit and the replacement are visible in game.
14. [ ] After quitting the game normally, Studio shows **Character changes restored**.
15. [ ] The official launcher then starts the game **without** Studio's changes and without a repair
        message.
16. [ ] *About › Report a bug › Save diagnostic ZIP* creates a ZIP; it contains no Windows user name,
        no game files and no pictures.

## Expected limitations (not failures)

- The Wiki does not open in a game started from Studio (official launcher needs administrator rights).
- Replaced characters can show wrong poses, blocking or weapons; dorm, voice and Attunement art are
  not replaced (Batch B/C).

## Optional

17. [ ] Install path with spaces and non-English letters (for example `D:\Spiele Ü\LUK.GG Studio`) works.
18. [ ] Running setup again with the same install folder keeps the edit and choices.
19. [ ] Uninstall (TESTERS.md section 12) leaves the official LUK.GG mods working.
