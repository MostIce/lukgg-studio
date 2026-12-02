"""Build a ready-to-edit .blend from an exported character .glb.

Run headless:
  blender --background --factory-startup --python blender/open_character.py
      -- IN.glb OUT.blend [PREVIEW.png]

It clears the default scene, imports the character, draws bones as thin sticks,
turns on textured shading, frames the view on the character, and saves.
"""

import math
import sys

import bpy
from mathutils import Euler, Vector

args = sys.argv[sys.argv.index("--") + 1 :]
glb, out_blend = args[0], args[1]
preview = args[2] if len(args) > 2 else None

# 1. empty scene
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj, do_unlink=True)

# 2. import
bpy.ops.import_scene.gltf(filepath=glb)

# 3. tidy: bones as sticks, no sphere shapes, drop helper collections
for coll in list(bpy.data.collections):
    if coll.name.startswith("glTF_not_exported"):
        for obj in list(coll.objects):
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.collections.remove(coll)
armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
for arm in armatures:
    arm.name = "Skeleton"
    arm.data.display_type = "STICK"
    for pb in arm.pose.bones:
        pb.custom_shape = None
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
for obj in meshes:
    obj.name = obj.name.split(":")[-1]  # "ast_1_05_cloth_012_lod0:mesh_cloth" -> "mesh_cloth"

# 4. make textures with alpha (eyebrows, lashes, transparent cloth) cut out cleanly
for mat in bpy.data.materials:
    if not mat.use_nodes:
        continue
    bsdf = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    tex = next((n for n in mat.node_tree.nodes if n.type == "TEX_IMAGE"), None)
    if bsdf and tex and any(k in mat.name for k in ("trans", "eyebrow", "eyelash")):
        mat.node_tree.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "DITHERED"

# 5. bounds of the character, for framing
corners = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
lo = Vector([min(c[i] for c in corners) for i in range(3)])
hi = Vector([max(c[i] for c in corners) for i in range(3)])
center = (lo + hi) / 2
height = hi.z - lo.z

# 6. viewport: textured shading, front view framed on the character
front = Euler((math.radians(85), 0, 0)).to_quaternion()
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type != "VIEW_3D":
            continue
        for space in area.spaces:
            if space.type == "VIEW_3D":
                space.shading.type = "MATERIAL"
                space.overlay.show_floor = True
                r3d = space.region_3d
                r3d.view_location = center
                r3d.view_rotation = front
                r3d.view_distance = height * 1.6
                r3d.view_perspective = "PERSP"

# 7. optional quick preview render (workbench, textured, flat lighting)
if preview:
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "FLAT"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.resolution_x, scene.render.resolution_y = 900, 1100
    scene.render.film_transparent = False
    cam_data = bpy.data.cameras.new("PreviewCam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = height * 1.15
    cam = bpy.data.objects.new("PreviewCam", cam_data)
    scene.collection.objects.link(cam)
    cam.location = (center.x, center.y - 5, center.z)
    cam.rotation_euler = (math.radians(90), 0, 0)
    scene.camera = cam
    scene.render.filepath = preview
    bpy.ops.render.render(write_still=True)
    cam.location = (center.x, center.y + 5, center.z)
    cam.rotation_euler = (math.radians(90), 0, math.radians(180))
    scene.render.filepath = preview.replace(".png", "_back.png")
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(cam, do_unlink=True)

bpy.ops.wm.save_as_mainfile(filepath=out_blend)
bones = sum(len(a.data.bones) for a in armatures)
print(f"AP_OK meshes={len(meshes)} bones={bones} height={height:.3f}")
