"""Validate the game's walk animation, then save the character in a clean rest pose.

Run headless:
  blender --background --factory-startup CHAR.blend --python blender/bake_walk.py
      -- ap_mod_tools.py [MOTION]
"""

import importlib.util
import sys

import bpy

args = sys.argv[sys.argv.index("--") + 1 :]
spec = importlib.util.spec_from_file_location("ap_mod_tools", args[0])
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)
mod.register()
motion = args[1] if len(args) > 1 else "Walk"
bpy.context.preferences.filepaths.save_version = 0
scene = bpy.context.scene
count = mod.autoload_motions(reload=True)
if motion not in mod._motions:
    print(f"AP FAILED no {motion} animation in {bpy.path.abspath(scene.ap_motion_dir)}")
    sys.exit(1)
scene.ap_motion = motion
if bpy.ops.ap.preview_motion() != {"FINISHED"}:
    print(f"AP FAILED {motion} could not be retargeted safely")
    sys.exit(1)
mod.stop_preview(mod.skeleton())
scene.frame_set(1)
bpy.ops.wm.save_mainfile()
print(f"AP {motion} validated; rest pose saved ({count} animations available)")
