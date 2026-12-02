"""Headless regression checks for one prepared character without saving it.

Run with Blender:
  blender --background CHARACTER.blend --python blender/validate_character.py -- ap_mod_tools.py

Every control the capability UI exposes must move vertices, chest controls may only move
outfit meshes, and every bundled game motion must produce a coherent pose.
"""

import importlib.util
import os
import sys
import traceback

import bpy
import numpy as np

args = sys.argv[sys.argv.index("--") + 1 :]
spec = importlib.util.spec_from_file_location("ap_mod_tools_validate", args[0])
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod  # Studio's register() looks itself up there
spec.loader.exec_module(mod)
mod.register()
scene = bpy.context.scene
arm = mod.skeleton()
failures = []


def reset():
    defaults = {key: slider[1] for key, slider in mod.SLIDERS.items()}
    if hasattr(mod, "set_slider_values"):  # Studio: one update instead of one per slider
        mod.set_slider_values(scene, defaults, update=False)
    else:
        for key, value in defaults.items():
            setattr(scene, f"ap_{key}", value)
    mod.recompute()


def snapshot():
    out = {}
    for obj in mod.shaped_meshes():
        keys = obj.data.shape_keys.key_blocks
        out[obj.name] = np.array([point.co[:] for point in keys[mod.REGION_KEY].data])
    return out


def reference_limb_poses(motion, rest):
    """Known-good world-delta mapping used before the 0.9.10 local-axis regression."""
    names = [str(name) for name in motion["names"]]
    index = {name: i for i, name in enumerate(names)}
    out = {}
    for name in ("Hips", "Head", "LeftHand", "RightHand", "LeftFoot", "RightFoot"):
        i = index.get(name)
        if i is None or name not in rest:
            continue
        source_rest = mod.C @ motion["rest_world"][i] @ mod.C_INV
        source_anim = np.einsum("ij,fjk,kl->fil", mod.C, motion["world"][:, i], mod.C_INV)
        out[name] = source_anim @ np.linalg.inv(source_rest) @ rest[name]
    return mod.normalize_target_orientation(out, rest)


try:
    mod.stop_preview(arm)
    scene.frame_set(1)
    if not scene.ap_ready:
        bpy.ops.ap.setup_shaping()
    capabilities = mod.model_capabilities(refresh=True)
    print("AP capabilities " + repr(capabilities))
    for key, slider in mod.SLIDERS.items():
        group = slider[4]
        if group in ("Chest", "Breasts") and not capabilities["chest_shape"]:  # Studio: Breasts
            continue
        if group == "Clothes" and not capabilities["skirt"]:
            continue
        reset()
        if key in ("chest_shape", "chest_soft", "chest_round"):  # these show above size 1
            scene.ap_chest_size = 1.3
        if key == "butt_upper":
            scene.ap_butt_size = 1.3
        if key.startswith("belly_") and key not in ("belly_fold",):
            scene.ap_belly = 1.3
        if key == "belly_fold_height":
            scene.ap_belly_fold = 0.6
        mod.recompute()
        before = snapshot()
        value = slider[3] if abs(slider[3] - slider[1]) > 1e-6 else slider[2]
        setattr(scene, f"ap_{key}", value)
        mod.recompute()
        changed = {}
        for obj in mod.shaped_meshes():
            after = snapshot()[obj.name]
            moved = np.linalg.norm(after - before[obj.name], axis=1) > 1e-6
            changed[obj.name] = int(moved.sum())
        total = sum(changed.values())
        if total < 10:
            failures.append(f"{key}: only {total} vertices moved")
        if group in ("Chest", "Breasts"):
            escaped = sum(
                count
                for obj in mod.shaped_meshes()
                if "_cloth_" not in obj.get("ap_part", "")
                for count in (changed[obj.name],)
            )
            if escaped:
                failures.append(f"{key}: moved {escaped} head/hair/accessory vertices")
        print(f"AP slider {key}: {total} vertices")
    reset()
    if capabilities["chest_shape"]:  # chest Size: 2.2 at most, unless Larger sizes is on
        scene.ap_chest_size = 3.0
        if abs(scene.ap_chest_size - mod.CHEST_MAX) > 1e-6:
            failures.append(f"chest_size: {scene.ap_chest_size} above 2.2 without Larger sizes")
        mod.recompute()
        before = snapshot()
        scene.ap_chest_large = True
        scene.ap_chest_size_large = 3.0
        mod.recompute()
        moved = sum(
            int((np.linalg.norm(snapshot()[name] - points, axis=1) > 1e-6).sum())
            for name, points in before.items()
        )
        if abs(scene.ap_chest_size - 3.0) > 1e-6 or moved < 10:
            failures.append(
                f"chest Larger sizes: size {scene.ap_chest_size}, {moved} vertices moved"
            )
        print(f"AP chest Larger sizes: {moved} vertices")
        scene.ap_chest_large = False
        reset()

    motion_dir = os.path.join(os.path.dirname(bpy.data.filepath), "motions")
    count = mod.load_motions(motion_dir) if os.path.isdir(motion_dir) else 0
    rest = mod.rest_matrices(arm)
    for key, motion in mod._motions.items():
        try:
            poses, _frames, _order = mod.motion_poses(arm, motion, 1)
            mod.validate_poses(poses, rest)
            expected = reference_limb_poses(motion, rest)
            for name, matrices in expected.items():
                error = float(np.max(np.abs(poses[name] - matrices)))
                if error > 1e-5:
                    failures.append(
                        f"motion {key}: {name} uses the wrong animation axis ({error:.3g})"
                    )
        except Exception as exc:
            failures.append(f"motion {key}: {exc}")
    print(f"AP motions: {count} coherent")
except Exception:
    failures.append(traceback.format_exc())
finally:
    mod.stop_preview(arm)
    reset()

for failure in failures:
    print("AP FAILED " + failure.replace("\n", " | "))
if failures:
    raise SystemExit(1)
print("AP validation passed")
