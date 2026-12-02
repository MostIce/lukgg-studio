"""Make an opened character .blend ready to edit with the AP Mod add-on, check that every
slider and jiggle zone works on this body, then reset and save.

Run headless:
  blender --background --factory-startup CHAR.blend --python blender/prepare_character.py
      -- ap_mod_tools.py MOD_NAME
Prints "AP ..." summary lines; "AP FAILED ..." when a check did not pass.
"""

import importlib.util
import sys
import traceback

import bpy

args = sys.argv[sys.argv.index("--") + 1 :]
addon_path, mod_name = args[0], args[1]
spec = importlib.util.spec_from_file_location("ap_mod_tools", addon_path)
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)
mod.register()
scene = bpy.context.scene
arm = mod.skeleton()
notes, failed = [], []

bpy.context.preferences.filepaths.save_version = 0  # no .blend1 copies
if bpy.ops.ap.setup_shaping() != {"FINISHED"} or arm is None:
    print("AP FAILED no game character in this file")
    sys.exit(1)
scene.ap_mod_dir = "//../../mods"  # workspace/characters/<character>/ -> workspace/mods
scene.ap_motion_dir = "//motions"
scene.ap_mod_name = mod_name

bones = {b.name for b in arm.data.bones}
notes.append("chest" if "LeftInnerBreast" in bones else "no chest bones")
skirt = [b for b in bones if "skirt" in b.lower()]
notes.append(f"skirt ({len(skirt)} bones)" if skirt else "no skirt")

try:  # every shape slider moves the body and nothing breaks
    for key, spec_ in mod.SLIDERS.items():
        lo, hi = spec_[2], spec_[3]
        setattr(scene, f"ap_{key}", hi if key != "skirt_length" or skirt else spec_[1])
    mod.recompute()
except Exception:
    failed.append("sliders: " + traceback.format_exc(limit=2).replace("\n", " | "))
for key, spec_ in mod.SLIDERS.items():
    setattr(scene, f"ap_{key}", spec_[1])
mod.recompute()

zones = []
for zone in mod.ZONES:
    try:
        count = mod.apply_zone(zone)
        carriers = sorted(
            {
                b.parent.name
                for s in mod.ZONES[zone][1]
                for b in mod.zone_bones(arm, mod.bone_name(zone, s))
            }
        )
        zones.append(f"{zone} {count} verts on {len(carriers)} bones")
        if not carriers and (zone != "bust" or mod.model_capabilities()["chest_shape"]):
            failed.append(f"{zone}: no carrying bones")
        mod.remove_zone(zone)
    except Exception:
        failed.append(f"{zone}: " + traceback.format_exc(limit=2).replace("\n", " | "))
for zone in mod.ZONES:
    setattr(scene, f"ap_jz_{zone}", False)
notes.append("zones ok: " + ", ".join(zones))

bpy.ops.wm.save_mainfile()
print("AP " + "; ".join(notes))
for f in failed:
    print("AP FAILED " + f)
