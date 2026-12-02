# Upstream relationships

## The original LUK.GG project (runtime dependency)

Studio is a companion application to
[luk-gg/azur-promilia-jp-mods](https://github.com/luk-gg/azur-promilia-jp-mods). The Studio
maintainer has the LUK.GG collaborators' full permission (recorded 2026-12-01) to proceed with the
Studio project and its GitHub publication, including the two adapted passages listed in the
notices, which are distributed as part of Studio under its MIT License (copyright holder: LUK.GG).
This record grants no other terms and does not relicense the original repository.

- **Source of truth:** the official core installed by `windows-install-azuprojp-mods.bat` in
  `%LOCALAPPDATA%\luk-mods\azur-promilia-jp` (or `LUKMODS_HOME`). Studio finds the game through it,
  reads module metadata (`mods/*/mod.json`), writes only the setting the user changes, and uses the
  core's own build code. Studio does not ship, fork or repair the core.
- **Signed updates:** the official core verifies an Ed25519-signed release manifest before the
  official launcher installs updates. Studio's *Check for updates* calls that same code read-only
  (`check-updates` in `studio/app/core-bridge.js`) and downloads nothing. Studio never changes the
  signing keys, manifests or update infrastructure. A local module that is not in the signed release
  is never touched by the updater.
- **Optional local modules:** any module in the user's LUK.GG mods folder with a valid `mod.json`
  appears in Studio's Game settings automatically. Studio does not include such modules.
- **Contributions:** changes to the core go to the original repository through the maintainer's fork.
  A separate, unpublished candidate exists that adds a Studio button to the official launcher. It
  reads `%LOCALAPPDATA%\LUK.GG Studio\studio.json`, which Studio writes. It needs the LUK.GG
  maintainers' agreement before any pull request.
- **Adapted code:** two small passages follow upstream code (listed in
  [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md#adapted-from-the-original-luk-gg-project)).

## AP Mod Launcher (forked editing tools)

Studio's editing component is a modified fork of the MIT-licensed
[AP Mod Launcher](https://github.com/ph1-st/ap-mod-launcher). It takes only the editing and
build tools; the launcher window, updater, bundled English data and camera features are excluded.

| Item | Value |
|---|---|
| Runtime archive pin | v0.9.16 release ZIP (SHA-256 in `studio/editor-upstream.json`) |
| Source base of the overlay | `5f830ee` (fresh-install hotfix after v0.9.16) |
| Integrated from v0.9.17 (`97481dc`) | builder `bust` physics group; editor shape engine as Studio's "shape engine 3" |
| Not taken | upstream butt balloon, thigh-back fill, thigh/butt split and moved butt frame; launcher, updater, English data |

Procedure for a new upstream release: fetch only verified release tags, classify changed files into
builder (`src/ap_modding`), editor (`blender/`) and launcher (excluded), merge per file outside the
repository, check that saved edits and presets reopen unchanged and renamed controls migrate, run
the tests, compare build output hashes, then record the result.

## Game-derived data generated locally (since 0.1.0-alpha.7)

Earlier versions shipped `proportion_preview_bindings.npz` (original skin weights for Blender's
proportion preview) and `body_repairs/anais_016.npz` (an optional fill mesh), both derived from game
meshes. Studio no longer distributes either:

- `ap_modding/preview_bindings.py` reads the same weights from the user's own game when an outfit is
  prepared, into `workspace\launcher\preview-bindings.npz`, and refreshes them after a game update.
  `data/preview_binding_meshes.json` lists which meshes (asset names only). The generated records
  were checked to be identical to the old file.
- The optional Anais 016 "Fill missing waist" surface can no longer be created; an edit that already
  contains it keeps it.
