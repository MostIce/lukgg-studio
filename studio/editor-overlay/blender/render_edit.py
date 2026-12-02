"""Render a saved edit's front/back preview (0.1.0-alpha.3) from a temporary COPY of its published
Blender project, with the same Workbench look and 720x960 frame as the original references
(render_reference.py). The editor add-on is never loaded (factory startup, no auto-run scripts):
the scene is evaluated natively, so the saved geometry, the height root scale, proportion
constraints and skirt/tail Mask modifiers apply exactly as saved. The copy is never saved.

job.json: {"blend", "front", "back", "proof", "variant", "scale" (the original reference's
ortho scale, or null)}. With a scale, both views start at the original framing, so a taller or
shorter edit looks taller or shorter next to the original; it only zooms out if it would clip.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text("utf-8"))
# (the .blend was opened by the command line: bpy.data is the copied project)
scene = bpy.context.scene
for obj in bpy.data.objects:
    if obj.type == "ARMATURE" and obj.animation_data:  # an editor motion preview: show the posed rest
        obj.animation_data.action = None
bpy.context.view_layer.update()
deps = bpy.context.evaluated_depsgraph_get()
layer = bpy.context.view_layer
meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render and o.name in layer.objects
          and not o.hide_get() and len(o.evaluated_get(deps).data.polygons)]
if not meshes:
    raise ValueError("No geometry to render in the saved edit")
# The game's own look: the editor project keeps raw game textures (hair stores a tint ramp), while
# the reference renderer's materials (PreviewExporter) resolve them. The same outfit's reference
# materials replace the project's materials by name; the editor never changes materials.
replaced = 0
if job.get("materials"):
    import re
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=job["materials"])
    imported = [o for o in bpy.data.objects if o not in before]
    base = lambda name: re.sub(r"\.\d{3}$", "", name)
    library = {}
    for obj in imported:
        for slot in obj.material_slots:
            if slot.material is not None:
                library.setdefault(base(slot.material.name), slot.material)
    for obj in meshes:
        for slot in obj.material_slots:
            if slot.material is not None and base(slot.material.name) in library:
                slot.material = library[base(slot.material.name)]  # (a private copy of the project)
                replaced += 1
    for obj in imported:
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.context.view_layer.update()
for obj in bpy.data.objects:  # only the shaped outfit: no helpers, lights or cameras from the editor
    if obj not in meshes:
        obj.hide_render = True
corners = [o.evaluated_get(deps).matrix_world @ Vector(c) for o in meshes for c in o.evaluated_get(deps).bound_box]
lo = Vector([min(c[i] for c in corners) for i in range(3)])
hi = Vector([max(c[i] for c in corners) for i in range(3)])
center, size = (lo + hi) / 2, hi - lo
scene.render.engine = "BLENDER_WORKBENCH"
scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = 720, 960, 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.film_transparent = True
scene.view_settings.view_transform = "Standard"
shading = scene.display.shading
shading.light, shading.color_type = "STUDIO", "TEXTURE"
shading.show_shadows = shading.show_cavity = True
shading.cavity_type = "BOTH"
shading.curvature_ridge_factor, shading.curvature_valley_factor = 1.1, 0.8
shading.show_specular_highlight = False
scene.display.render_aa = "16"
cam_data = bpy.data.cameras.new("Edit preview camera")
cam_data.type = "ORTHO"
fit = max(float(size.z), float(size.x) / (720 / 960)) * 1.14
cam_data.ortho_scale = float(job["scale"]) if job.get("scale") else fit
cam = bpy.data.objects.new("Edit preview camera", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
views = {}


def silhouette(path):
    image = bpy.data.images.load(path, check_existing=False)
    pixels = np.empty(720 * 960 * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    yy, xx = np.nonzero(pixels.reshape(960, 720, 4)[:, :, 3] > 0.025)
    if not len(xx):
        raise ValueError("The edit preview render is empty")
    return int(xx.min()), int(yy.min()), int(xx.max() + 1), int(yy.max() + 1)


for view, direction in (("front", -1), ("back", 1)):
    cam.location = (center.x, center.y + direction * max(5, float(size.y) * 3), center.z)
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = job[view]
    bpy.ops.render.render(write_still=True)
    for attempt in range(3):
        bounds = silhouette(job[view])
        bpy.context.view_layer.update()
        rotation = cam.matrix_world.to_3x3()
        dx = ((bounds[0] + bounds[2]) / 2 - 360) / 720 * cam_data.ortho_scale * (720 / 960)
        dy = ((bounds[1] + bounds[3]) / 2 - 480) / 960 * cam_data.ortho_scale
        need = max((bounds[2] - bounds[0]) / (720 * 0.86), (bounds[3] - bounds[1]) / (960 * 0.88))
        # with the original's scale, only zoom out (never in): the edit keeps its relative size
        scale = max(need, 1.0) if job.get("scale") else need
        if abs(scale - 1) < 0.02 and abs(dx) < 0.01 and abs(dy) < 0.01:
            break
        cam.location += rotation @ Vector((dx, dy, 0))
        cam_data.ortho_scale *= scale
        bpy.ops.render.render(write_still=True)
    views[view] = {"scale": cam_data.ortho_scale, "silhouettePixels": silhouette(job[view])}
Path(job["proof"]).write_text(json.dumps({
    "bounds": [list(lo), list(hi)], "views": views, "meshes": len(meshes), "size": [720, 960],
    "originalScale": job.get("scale"), "materialsReplaced": replaced,
    "editorLoaded": "ap_mod_tools" in sys.modules}), "utf-8")
print("EDIT_PREVIEW_OK " + job["variant"], flush=True)
