# Third-party notices

LUK.GG Studio's own source code is under the MIT License in [LICENSE](LICENSE). That license covers
only Studio's original code. It does **not** cover the components below, Azur Promilia or its game
content, the LUK.GG mod core, or any LUK.GG module.

## 1. Included in this repository and in Studio packages

### AP Mod Launcher editing and build tools (modified)

- **Source:** [ph1-st/ap-mod-launcher](https://github.com/ph1-st/ap-mod-launcher), base commit
  `5f830ee33f87e585ec45595c2c40d85ce3da6235` (v0.9.16 plus its fresh-install hotfix); editor
  features merged from v0.9.17 (`97481dca51fc5b0efb71e26f0087b011e56960ab`).
- **License:** MIT, Copyright (c) 2026 AP-Modding contributors. The full text is kept unchanged in
  [`studio/editor-overlay/AP-EDITOR-LICENSE.txt`](editor-overlay/AP-EDITOR-LICENSE.txt).
- **What Studio uses and changes:** `studio/editor-overlay/` contains the upstream editing and
  asset-build modules (`ap_modding/`, `blender/`), modified for Studio (outfit slots, replacements,
  shape engine 3, build caching, staged installation and recovery), together with Studio's own new
  modules. Pinned versions are in [`studio/editor-upstream.json`](editor-upstream.json).
  The AP launcher window, updater and its AGPL-licensed frontend are **not** used or included.

### Adapted from the original LUK.GG project

- **Source:** [luk-gg/azur-promilia-jp-mods](https://github.com/luk-gg/azur-promilia-jp-mods). That
  repository does not state a license. Studio is a companion application to it. The Studio
  maintainer has the LUK.GG collaborators' full permission (recorded 2026-12-01) to publish Studio,
  including the two adapted passages below as part of Studio under its MIT License. No other
  licensing terms are implied, and the original repository is not relicensed.
- **Adapted passages** (covered by that permission):
  - `studio/app/core-bridge.js`, the `check-updates` loop that lists files differing from the signed
    release, follows `core/launcher/launcher-hooks.js` (`checkForUpdates`).
  - `studio/tests/test_core_bridge.py`, the test stub `fingerprintOf`, reproduces
    `core/game-files/build-game-files.js` so the tests can match the core's build fingerprint.
- Everything else in `core-bridge.js` is Studio's own adapter. At run time it loads the user's
  **installed** official core; Studio does not include or distribute the core.

### Game-derived reference data (not covered by Studio's license)

- `studio/editor-overlay/ap_modding/data/art_packs.json`: names of game resource packs.
- `studio/editor-overlay/ap_modding/data/character_heights.json`: measured model heights.

These are factual identifiers and measurements, not game assets. Azur Promilia and its content
belong to their respective owners. Since 0.1.0-alpha.7 no data derived from game meshes is
included: the original skin weights for the Blender proportion preview are read from the user's
own game (`studio/editor-overlay/ap_modding/data/preview_binding_meshes.json` lists only which
meshes, by asset name). See `docs/UPSTREAM.md` in the Studio repository.

## 2. Downloaded separately by setup (not included)

`studio/setup.ps1` downloads these from their original publishers and checks each archive's SHA-256.
Their licenses stay with them in the installed folders.

| Component | Source | License | Installed notice |
|---|---|---|---|
| AP Mod Launcher v0.9.16 release archive (only its `python/`, `blender/`, `src/`, `LICENSE`, `THIRD-PARTY.txt` are extracted) | github.com/ph1-st/ap-mod-launcher releases | MIT (tools); its `THIRD-PARTY.txt` lists the rest | `Components\Editor\LICENSE`, `THIRD-PARTY.txt` |
| Blender 5.3 (unmodified, inside that archive) | blender.org | GPL-3.0-or-later | `Components\Editor\blender\app\Blender 5.3\license` |
| Python 3.13 (python-build-standalone, inside that archive) | python.org / astral-sh | PSF-2.0 | `Components\Editor\python\LICENSE.txt` |
| NumPy 2.5.5 | numpy.org | BSD-3-Clause (with 0BSD, MIT, Zlib, CC0-1.0 parts) | `python\Lib\site-packages\*.dist-info` |
| Pillow 13.0.0 | python-pillow.org | MIT-CMU | same |
| UnityPy 1.25.4 | github.com/K0lb3/UnityPy | MIT | same |
| PyCryptodome 4.6.0 | pycryptodome.org | BSD-2-Clause, Unlicense, MIT | same |
| lz4, brotli, etcpak, texture2ddecoder, astc-encoder-py, fsspec, attrs, archspec, tpk_ar, pyfmodex, fmod_toolkit, pip | PyPI | BSD / MIT / Apache-2.0-or-MIT (see each) | same |
| Node.js v24.22.3 (OpenJS-signed `node.exe`) | nodejs.org | MIT (plus the notices in its LICENSE) | `Components\Node\LICENSE` |

The FMOD library that `fmod_toolkit` can load is not included (Studio never exports audio).

## 3. Used at run time, never distributed

- **The official LUK.GG mod core and modules**, installed by the user with the official installer
  from [luk-gg/azur-promilia-jp-mods](https://github.com/luk-gg/azur-promilia-jp-mods). Studio reads
  and calls the installed core, and installs updates only through the official launcher.
- **Azur Promilia (JP)** and its files. Character artwork and previews are created on the user's
  computer from their own installed game and are never included in this repository or in packages.
- Modules a user installs into their own LUK.GG folder (including unpublished ones) are only read
  from that folder.

## 4. Fonts and branding

Fonts come from Windows and are not redistributed. The Studio logo is an original vector drawing.
"LUK.GG" is the community project behind the original mods. Studio is its separate companion
application; it is not part of the mod core's signed releases and does not replace them.
