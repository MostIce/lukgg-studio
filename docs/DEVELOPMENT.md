# Development

## Layout

| Path | Contents |
|---|---|
| `studio/app/WpfApp.cs`, `Window.xaml` | WPF desktop (C# 5, built by `studio/build.ps1` with the in-box .NET Framework compiler) |
| `studio/app/service.py`, `core-bridge.js` | Local JSON command service; Node bridge to the installed LUK.GG core (0.3–0.5 layouts) |
| `studio/app/*.py` | Selection model, diagnostics, official-core integration, game launch, preview jobs |
| `studio/editor-overlay/ap_modding/` | Catalog/index, outfit slots, edits, asset builder, staging, journaled recovery |
| `studio/editor-overlay/blender/` | Blender editor panels, shaping, export, isolated renders |
| `studio/tests/` | Automated regression tests |
| `studio/setup.ps1`, `build.ps1` | Installer/updater and desktop build |
| `studio/editor-upstream.json`, `node-runtime.json` | Pinned dependency versions and hashes |

Versioning: `studio/app/release.json` holds `version` (SemVer, public) and `build` (four-part
Windows version that keeps increasing). Update it and `studio/CHANGELOG.md` with every release.

## Set up a development install

Use a dedicated folder; never test in your everyday install.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\studio\setup.ps1 -InstallRoot "D:\LUK.GG Studio Dev" -DownloadRoot "D:\LUK.GG Studio Dev setup"
```

Rebuild only the desktop into a staging folder: `& .\studio\build.ps1 -InstallRoot <stage>`, then
check that it loads: `Start-Process <stage>\LUK.GG.exe -ArgumentList '--validate-ui','"<stage>\ui.txt"' -Wait`.

## Tests

```powershell
$env:LUKGG_EDITOR_SOURCE = (Resolve-Path studio/editor-overlay).Path
$env:PYTHONPATH = $env:LUKGG_EDITOR_SOURCE
$env:PYTHONDONTWRITEBYTECODE = "1"
$env:STUDIO_TEST_ROOT = "D:\LUK.GG Studio Dev tests"; $env:LUKGG_TEST_ROOT = $env:STUDIO_TEST_ROOT
$env:LUKGG_TEST_NODE = "D:\LUK.GG Studio Dev\Components\Node\node.exe"   # optional
& "D:\LUK.GG Studio Dev\Components\Editor\python\python.exe" -X utf8 -m unittest discover -s studio/tests -p "test_*.py"
```

A UI pass or the unit tests cannot establish gameplay compatibility: check changes in game with a
test account, and compare rest and animated poses before calling a mesh or rig change fixed.

## Rules for changes that touch game files

- Stage new builds separately, verify, then switch. Never edit installed files in place.
- Game-file changes need the game and the official launcher to be closed.
- Preserve users' saved edits, presets, choices, recovery journals and the official core's backups.
- Do not extend any path to bypass game protections.

## Third-party updates

Studio's editing tools follow AP Mod Launcher releases selectively (see
[UPSTREAM.md](UPSTREAM.md)). Take only verified release tags, merge per file, and record the result
in `studio/editor-upstream.json`, `THIRD-PARTY-NOTICES.md` and the changelog.
