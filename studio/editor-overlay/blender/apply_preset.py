"""Apply a preset to a character .blend, save it, and optionally export its mod.

Run headless:
  blender --background --factory-startup CHAR.blend --python blender/apply_preset.py
      -- ap_mod_tools.py PRESET.json MOD_NAME MODS_DIR [--export]
Prints "AP ..." lines; "AP FAILED ..." on errors.
"""

import importlib.util
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1 :]
addon_path, preset, mod_name, mods_dir = args[:4]
export = "--export" in args
spec = importlib.util.spec_from_file_location("ap_mod_tools", addon_path)
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod  # Studio's register() looks itself up there
spec.loader.exec_module(mod)
mod.register()
bpy.context.preferences.filepaths.save_version = 0
scene = bpy.context.scene
if not scene.ap_ready and bpy.ops.ap.setup_shaping() != {"FINISHED"}:
    print("AP FAILED no game character in this file")
    sys.exit(1)
mod.migrate_zones()
for note in mod.load_preset(scene, preset) or ():  # adjusted values are reported, never silent
    print("AP note " + note)
scene.ap_mod_name = mod_name
bpy.ops.wm.save_mainfile()
zones = [z for z in mod.ZONES if getattr(scene, f"ap_jz_{z}")]
line = f"preset applied (zones: {', '.join(zones) or 'none'})"
if export:
    out, manifest = mod.export_mod(mod_name, mods_dir)
    counts = {a: sum(e["action"] == a for e in manifest["edits"]) for a in ("shape", "skin")}
    line += f"; exported {counts['shape']} reshaped meshes, {len(manifest['jiggle'])} jiggle bones"
    if manifest.get("skirt_length"):
        line += f", skirt x{manifest['skirt_length']:.2f}"
print("AP " + line)
