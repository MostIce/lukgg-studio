"""AP Editor: Blender reduced to one character view and the AP sliders.

Started by the AP Mod Launcher (Edit):
  blender --factory-startup CHARACTER.blend --python blender/ap_editor.py --
      --name NAME --mods DIR --presets DIR --edits DIR [--motions DIR] [--title TEXT]

- Right mouse drag rotates, left mouse drag pans, the wheel zooms. Nothing can be selected,
  moved or deleted by accident; every other bar, menu and panel is hidden.
- The sidebar has the body sliders, clothes (skirt length, skirt/tail removal), jiggle,
  a test animation, presets and Save. Save keeps the outfit's one saved edit: the project
  as DIR of --edits/NAME.blend and the export as a mod folder (see ap_modding.studio_edits).
--factory-startup keeps the editor apart from the user's own Blender settings and add-ons.
"""

import argparse
import importlib.util
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))


def _parse():
    parser = argparse.ArgumentParser()
    for name in ("name", "mods", "presets", "edits", "motions", "title", "character-id", "skin", "base-revision"):
        parser.add_argument(f"--{name}", default="")
    return parser.parse_known_args(
        sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    )[0]


ARGS = _parse()

if "ap_mod_tools" in sys.modules:
    tools = sys.modules["ap_mod_tools"]
else:
    spec = importlib.util.spec_from_file_location(
        "ap_mod_tools", os.path.join(HERE, "ap_mod_tools.py")
    )
    tools = importlib.util.module_from_spec(spec)
    sys.modules["ap_mod_tools"] = tools
    spec.loader.exec_module(tools)
    tools.register()

CATEGORY = "LUK.GG"


# =========================================================================== save
def _edits_api():
    """Studio's persistent-edit commit (ap_modding is on sys.path through ap_mod_tools)."""
    from ap_modding import studio_edits

    return studio_edits


BASE = [ARGS.base_revision]  # the saved edit this window opened; updated after each save
SAVING = [False]


def edit_file(name):
    return os.path.join(ARGS.edits, name + ".blend")


def save_edit(scene, save_working_copy=True):
    """Save this window's edit as the outfit's one saved edit.

    The edit is exported to fresh staging, the working copy is saved and copied there, and
    studio_edits.commit publishes project and export together. A refusal or failure keeps
    the last valid saved edit unchanged and leaves this window's work as it is."""
    api = _edits_api()
    name = ARGS.name
    mods = bpy.path.abspath(scene.ap_mod_dir) or ARGS.mods
    txn = api.transaction(ARGS.edits, mods, name)
    import shutil

    try:
        os.makedirs(txn["folder"], exist_ok=True)
        tools.export_mod(name, mods, staged=txn["mod"], source_blend=edit_file(name))
        if save_working_copy:  # after the export, so the project keeps what export settled
            SAVING[0] = True  # Blender's save handler below must not export a second time
            try:
                result = bpy.ops.wm.save_mainfile()
            finally:
                SAVING[0] = False
            if "FINISHED" not in result:
                raise RuntimeError("Blender did not save the working copy")
        shutil.copyfile(bpy.data.filepath, txn["blend"])
        result = api.commit(ARGS.edits, mods, txn, BASE[0], pid=os.getpid())
    except Exception:
        api.discard(txn)
        raise
    BASE[0] = result["revision"]
    return result


class AP_OT_editor_save(bpy.types.Operator):
    bl_idname = "ap.editor_save"
    bl_label = "Save edit"
    bl_description = "Save this outfit's character edit (Studio reopens it the next time you edit this outfit)"

    def execute(self, context):
        if not ARGS.name or not ARGS.edits:
            self.report({"ERROR"}, "This window was not opened by LUK.GG Studio; it cannot save an edit")
            return {"CANCELLED"}
        try:
            result = save_edit(context.scene)
        except Exception as exc:
            self.report({"ERROR"}, f"Not saved: {exc}")
            return {"CANCELLED"}
        if result["build_changed"]:
            self.report({"INFO"}, "Saved. Prepare in LUK.GG to use the change in the game.")
        else:
            self.report({"INFO"}, "Saved. Nothing that affects the game changed, so no rebuild is needed.")
        return {"FINISHED"}


def _working_copy(filepath):
    unsaved = os.path.normcase(os.path.abspath(os.path.join(ARGS.edits, ".unsaved")))
    return os.path.normcase(os.path.dirname(os.path.abspath(filepath))) == unsaved


@bpy.app.handlers.persistent
def save_with_blender(filepath, *_):
    """Blender's own Save (for example Save when closing the window) saves the edit too."""
    if not isinstance(filepath, str) or not filepath:
        filepath = bpy.data.filepath
    if SAVING[0] or not ARGS.name or not ARGS.edits or not filepath or not tools.game_meshes():
        return
    if not _working_copy(filepath):
        return  # saved somewhere else on purpose
    try:
        save_edit(bpy.context.scene, save_working_copy=False)
        print(f"AP editor: saved {ARGS.name}")
    except Exception as exc:  # never break Blender's own save; keep the work for Studio to report
        try:
            kept = _edits_api().keep_working_copy(ARGS.edits, ARGS.name, filepath, f"Save failed: {exc}")
        except Exception:
            kept = None
        print(f"AP editor: the edit {ARGS.name} was not saved: {exc}. Working copy kept: {kept}")


@bpy.app.handlers.persistent
def release_lock(*_):
    try:
        _edits_api().release(ARGS.edits, ARGS.name, os.getpid())
    except Exception:
        pass


# =========================================================================== panels
class EditorPanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY

    @classmethod
    def poll(cls, context):
        return bool(tools.game_meshes()) and context.scene.ap_ready


class AP_PT_editor(EditorPanel, bpy.types.Panel):
    bl_label = "Edit"

    @classmethod
    def poll(cls, context):
        return True

    def draw_header(self, context):
        self.layout.label(text=ARGS.title or "")

    def draw(self, context):
        scene = context.scene
        layout = self.layout
        if not tools.game_meshes():
            layout.label(text="This file has no character", icon="ERROR")
            return
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator("ap.editor_save", text="Save edit", icon="FILE_TICK")
        box = layout.box()
        box.label(text="Presets", icon="PRESET")
        row = box.row(align=True)
        row.prop(scene, "ap_preset", text="")
        row.operator("ap.preset_apply", text="Apply")
        row.operator("ap.preset_delete", text="Delete", icon="TRASH")
        row = box.row(align=True)
        row.prop(scene, "ap_preset_name", text="")
        row.operator("ap.preset_save", text="Save preset")
        # body shape only: height, proportions, clothes, jiggle and saved presets stay
        box.operator("ap.reset_sliders", text="Reset body shape", icon="LOOP_BACK")
        tools.draw_engine_notice(layout, scene)
        layout.label(text="Shape: body sections below. Rig: height and proportions.")
        layout.label(text="Physics: Jiggle. Saved presets keep all three.")


class AP_PT_editor_height(EditorPanel, bpy.types.Panel):
    bl_label = "Character height"

    def draw(self, context):
        tools.draw_height_controls(self.layout, context.scene)


class AP_PT_editor_proportions(EditorPanel, bpy.types.Panel):
    bl_label = "Proportion correction"
    bl_parent_id = "AP_PT_editor_height"

    def draw(self, context):
        tools.draw_proportion_controls(self.layout, context.scene)


class AP_PT_editor_shape(EditorPanel, bpy.types.Panel):
    bl_label = "Butt"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        draw_shape_group(self.layout, context.scene, "Butt")


def draw_shape_group(layout, scene, group):
    col = layout.column(align=True)
    for key, spec in tools.SLIDERS.items():
        if spec[4] == group and key not in tools.HIDDEN_SLIDERS:
            tools.draw_slider(col, scene, key)  # each slider has its own reset
    op = layout.operator("ap.reset_shape_group", text="Reset this section", icon="LOOP_BACK")
    op.group = group


class AP_PT_editor_ribcage(EditorPanel, bpy.types.Panel):
    bl_label = "Chest & ribcage"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        self.layout.label(text="Torso shape; breast volume is separate")
        draw_shape_group(self.layout, context.scene, "Chest & ribcage")


class AP_PT_editor_shal_torso(EditorPanel, bpy.types.Panel):
    bl_label = "Torso morphs"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return super().poll(context)

    def draw(self, context):
        tools.torso_api().draw_controls(self.layout, context.scene)


class AP_PT_editor_thighs(EditorPanel, bpy.types.Panel):
    bl_label = "Thighs"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        draw_shape_group(self.layout, context.scene, "Thighs")


class AP_PT_editor_lower_legs(EditorPanel, bpy.types.Panel):
    bl_label = "Leg thickness & calves"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        draw_shape_group(self.layout, context.scene, "Lower legs")


class AP_PT_editor_arms(EditorPanel, bpy.types.Panel):
    bl_label = "Arms"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        draw_shape_group(self.layout, context.scene, "Arms")


class AP_PT_editor_breasts(EditorPanel, bpy.types.Panel):
    bl_label = "Breasts"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        if not tools.model_capabilities()["chest_shape"]:
            self.layout.label(text="Breast shaping is unavailable for this outfit", icon="INFO")
            return
        if not tools.slider_active(context.scene, "chest_shape"):
            self.layout.label(text="Depth and Roundness shape a changed breast:", icon="INFO")
            self.layout.label(text="move Size, Softness or Lift first")
        draw_shape_group(self.layout, context.scene, "Breasts")


class AP_PT_editor_other_shape(EditorPanel, bpy.types.Panel):
    bl_label = "Waist, hips & belly"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        for group in ("Body", "Belly"):
            self.layout.label(text=group)
            if group == "Belly":
                tools.draw_belly_hint(self.layout, context.scene)
            draw_shape_group(self.layout, context.scene, group)
        self.layout.operator("ap.reset_sliders", text="Reset body shape", icon="LOOP_BACK")


class AP_PT_editor_neck(EditorPanel, bpy.types.Panel):
    bl_label = "Neck & overall fullness"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        self.layout.label(text="Mesh shape; Proportions scale the rig")
        for group in ("Neck", "Overall"):
            self.layout.label(text=group)
            draw_shape_group(self.layout, context.scene, group)


# Friendly names for the outfit's separate meshes (the game's own names otherwise).
PIECE_NAMES = {
    "mesh_cloth": "Outfit and body", "mesh_clothtrans": "Outfit (sheer layer)",
    "mesh_cloth01": "Outfit piece 2", "mesh_clothtrans01": "Outfit piece 2 (sheer layer)",
    "mesh_hair": "Hair", "mesh_hair01": "Hair (second part)", "mesh_head": "Head and face",
    "mesh_eye": "Eyes", "mesh_eyebrow": "Eyebrows",
}
# Removing these leaves the character without a face: listed, but kept apart.
ESSENTIAL = ("mesh_head", "mesh_eye", "mesh_eyebrow")


class AP_PT_editor_clothes(EditorPanel, bpy.types.Panel):
    bl_label = "Clothes & accessories"

    def draw(self, context):
        scene = context.scene
        layout = self.layout
        capabilities = tools.model_capabilities()
        col = layout.column(align=True)
        if capabilities["skirt"]:
            tools.draw_slider(col, scene, "skirt_length")  # with its own reset
            col.prop(scene, "ap_remove_skirt", text="Remove skirt in the game")
        if capabilities["tail"]:
            col.prop(scene, "ap_remove_tail", text="Remove tail in the game")
        if not capabilities["clothes"]:
            col.label(text="No skirt or tail to adjust in this outfit", icon="INFO")
        tools.body_repair_api().draw_controls(col, scene)
        box = layout.box()
        box.label(text="Pieces (untick to remove in the game)")
        meshes = sorted((o for o in tools.game_meshes() if not o.get("ap_body_repair")),
                        key=lambda o: (o["ap_mesh_name"] in ESSENTIAL, o["ap_mesh_name"]))
        for obj in meshes:
            name = obj["ap_mesh_name"]
            row = box.row()
            row.active = name not in ESSENTIAL or not obj.ap_keep
            row.prop(obj, "ap_keep", text=PIECE_NAMES.get(name, name))
        box.label(text="Pieces that share one mesh (trims, frills, straps)", icon="INFO")
        box.label(text="move with it; only the skirt and tail separate")


class AP_PT_editor_jiggle(EditorPanel, bpy.types.Panel):
    bl_label = "Jiggle and physics"

    def draw(self, context):
        scene = context.scene
        layout = self.layout
        capabilities = tools.model_capabilities()
        if capabilities["native_chest"]:
            layout.label(text="Chest physics: built into the game", icon="CHECKMARK")
        else:
            layout.label(text="This outfit has no native chest physics", icon="INFO")
        for zone, (label, _, _) in tools.ZONES.items():
            on = getattr(scene, f"ap_jz_{zone}")
            row = layout.row(align=True)
            op = row.operator(
                "ap.jiggle_toggle",
                text=label,
                icon="CHECKBOX_HLT" if on else "CHECKBOX_DEHLT",
                depress=on,
            )
            op.zone = zone
            sub = row.row(align=True)
            sub.enabled = on
            sub.prop(scene, f"ap_ja_{zone}", text="Amount", slider=True)
        box = layout.box()
        box.row().prop(scene, "ap_phys_part", expand=True)
        part = scene.ap_phys_part
        if part == "chest" and not capabilities["native_chest"]:
            box.label(text="Chest physics is unavailable on this rig", icon="INFO")
            return
        for key, spec in tools.PHYSICS.items():
            if part == "chest" and key in ("limit", "reach"):
                continue
            if key == "bounce" and part != "thighs":
                continue
            if key == "limit":
                box.prop(scene, f"ap_phys_{part}_axis", text="Limit")
                box.prop(scene, f"ap_phys_{part}_limit", text="Allowed", slider=True)
                continue
            box.prop(scene, f"ap_phys_{part}_{key}", text=spec[0], slider=True)
        if part != "chest" and not getattr(scene, f"ap_jz_{part}"):
            box.label(text=f"{part.capitalize()} jiggle is off", icon="INFO")
        elif part == "bust":
            box.label(text="Adds to the game's own chest physics", icon="INFO")
        feel = tools.spring_feel(
            getattr(scene, f"ap_phys_{part}_spring"), getattr(scene, f"ap_phys_{part}_damping")
        )
        box.label(text=feel)
        box.operator("ap.physics_default", text="Default for this part", icon="LOOP_BACK")


class AP_PT_editor_motion(EditorPanel, bpy.types.Panel):
    bl_label = "Test animation"

    def draw(self, context):
        scene = context.scene
        layout = self.layout
        layout.prop(scene, "ap_motion", text="")
        layout.prop(scene, "ap_preview_speed", text="Speed", slider=True)
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator("ap.preview_motion", text="Play", icon="PLAY")
        row.operator("ap.stop_preview", text="Stop", icon="PAUSE")


CLASSES = (
    AP_OT_editor_save,
    AP_PT_editor,
    AP_PT_editor_height,
    AP_PT_editor_proportions,
    AP_PT_editor_shape,
    AP_PT_editor_thighs,
    AP_PT_editor_lower_legs,
    AP_PT_editor_arms,
    AP_PT_editor_ribcage,
    AP_PT_editor_shal_torso,
    AP_PT_editor_breasts,
    AP_PT_editor_other_shape,
    AP_PT_editor_neck,
    AP_PT_editor_clothes,
    AP_PT_editor_jiggle,
    AP_PT_editor_motion,
)


# =========================================================================== the window
def _all_subclasses(cls):
    for sub in cls.__subclasses__():
        yield sub
        yield from _all_subclasses(sub)


def hide_other_panels():
    """Only the editor's panels stay in the 3D view's sidebar."""
    for cls in list(_all_subclasses(bpy.types.Panel)):
        if cls in CLASSES or not getattr(cls, "is_registered", False):
            continue
        if getattr(cls, "bl_space_type", "") == "VIEW_3D" and getattr(
            cls, "bl_region_type", ""
        ) in ("UI", "TOOLS", "HUD"):
            try:
                bpy.utils.unregister_class(cls)
            except RuntimeError:
                pass


# keymaps whose every item is switched off: selecting, transforming, editing, tools
QUIET_KEYMAPS = (
    "3D View",
    "3D View Generic",
    "Object Mode",
    "Object Non-modal",
    "Pose",
    "Armature",
    "Mesh",
    "Frames",
    "Animation",
    "Outliner",
)


def _plain(item):
    return not (item.shift or item.ctrl or item.alt or item.oskey)


def set_controls():
    """Right drag: rotate. Left drag: pan. Wheel: zoom. Space: play/stop. Ctrl+S: save.

    Blender's own navigation items are switched to these buttons in the active (user)
    keymap; items added through the add-on keyconfig are not picked up at start-up."""
    user = bpy.context.window_manager.keyconfigs.user
    for km in user.keymaps:
        if km.name in QUIET_KEYMAPS or km.name.startswith("3D View Tool"):
            for item in km.keymap_items:
                item.active = False
    view = user.keymaps["3D View"]
    for item in view.keymap_items:
        if item.idname == "view3d.rotate" and item.type == "MIDDLEMOUSE" and _plain(item):
            item.type, item.active = "RIGHTMOUSE", True
        elif item.idname == "view3d.move" and item.type == "MIDDLEMOUSE" and item.shift:
            item.type, item.shift, item.active = "LEFTMOUSE", False, True
        elif item.idname == "view3d.zoom" and item.type in ("WHEELINMOUSE", "WHEELOUTMOUSE"):
            item.active = _plain(item)
        elif item.idname == "view3d.view_all" and item.type == "HOME" and _plain(item):
            item.active = True
    view.keymap_items.new("view3d.move", "MIDDLEMOUSE", "PRESS")
    for item in user.keymaps["Frames"].keymap_items:
        if item.idname == "screen.animation_play" and item.type == "SPACE" and _plain(item):
            item.active = True
    window_km = user.keymaps["Window"]
    for item in window_km.keymap_items:
        if item.idname in (
            "wm.save_mainfile",
            "wm.save_as_mainfile",
            "wm.open_mainfile",
            "wm.read_homefile",
            "wm.link",
            "wm.append",
            "wm.call_menu",
        ):
            item.active = False
    window_km.keymap_items.new("ap.editor_save", "S", "PRESS", ctrl=True)


def tidy_view(space):
    space.show_region_toolbar = False
    space.show_region_header = False
    space.show_region_tool_header = False
    space.show_region_ui = True
    space.show_gizmo = False
    overlay = space.overlay
    overlay.show_overlays = True
    for flag in (
        "show_bones",
        "show_extras",
        "show_outline_selected",
        "show_object_origins",
        "show_relationship_lines",
        "show_cursor",
        "show_text",
        "show_stats",
        "show_axis_x",
        "show_axis_y",
    ):
        if hasattr(overlay, flag):
            setattr(overlay, flag, False)
    shading = space.shading
    if shading.type == "WIREFRAME":
        shading.type = "SOLID"
    if shading.type == "SOLID":
        shading.color_type = "TEXTURE"
        shading.light = "STUDIO"


def simplify_window():
    """One big character view with the sidebar; top bar, status bar and other editors gone."""
    wm = bpy.context.window_manager
    if not wm.windows:
        return 0.2
    window = wm.windows[0]
    screen = window.screen
    if not screen.show_fullscreen:
        area = max(screen.areas, key=lambda a: a.width * a.height)
        if area.type != "VIEW_3D":
            views = [a for a in screen.areas if a.type == "VIEW_3D"]
            area = views[0] if views else area
            area.type = "VIEW_3D"
        region = next(r for r in area.regions if r.type == "WINDOW")
        with bpy.context.temp_override(window=window, screen=screen, area=area, region=region):
            bpy.ops.screen.screen_full_area(use_hide_panels=True)
    for area in window.screen.areas:
        if area.type != "VIEW_3D":
            continue
        tidy_view(area.spaces.active)
        for region in area.regions:
            if region.type == "UI" and hasattr(region, "active_panel_category"):
                try:
                    region.active_panel_category = CATEGORY
                except (AttributeError, TypeError):
                    pass
        region = next(r for r in area.regions if r.type == "WINDOW")
        screen = window.screen
        with bpy.context.temp_override(window=window, screen=screen, area=area, region=region):
            bpy.ops.view3d.view_all(center=False)
        area.tag_redraw()
    return None


def prepare_scene():
    scene = bpy.context.scene
    prefs = bpy.context.preferences
    prefs.filepaths.save_version = 0  # no .blend1 copies
    prefs.view.show_splash = False
    if ARGS.motions:
        scene.ap_motion_dir = ARGS.motions
    if ARGS.mods:
        scene.ap_mod_dir = ARGS.mods
    if ARGS.presets:
        scene.ap_preset_dir = ARGS.presets
    if ARGS.name:
        scene.ap_mod_name = ARGS.name
    if tools.game_meshes():
        tools.stop_preview(tools.skeleton())
        scene.frame_set(1)
    tools.prepare_height(scene, ARGS.character_id, ARGS.skin, hints=(ARGS.motions,))
    if tools.game_meshes() and not scene.ap_ready:
        bpy.ops.ap.setup_shaping()
    elif tools.game_meshes() and scene.get("ap_shape_engine_revision", 0) < tools.SHAPE_ENGINE_REVISION:
        # An edit made before shape engine 3 keeps its shape: its changed parts stay at
        # revision 2 until one of their sliders moves (tools.migrate_engine). Only edits from
        # before Studio's revision 2 are recomputed, as 1.3 did, with the same result; sculpt
        # edits are preserved and the file stays unsaved until the user chooses Save.
        if tools.migrate_engine(scene):
            tools.recompute()
    if getattr(scene, "ap_hide_skirt", False):
        scene.ap_hide_skirt = False  # (the removed preview-only toggle; never affects the game)
    tools.body_repair_api().ensure(scene)
    tools.torso_api().update(scene)
    if tools.game_meshes() and not tools.model_capabilities(refresh=True)["native_chest"]:
        scene.ap_phys_part = "butt"
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    bpy.context.view_layer.objects.active = None  # Blender's own Item tab has nothing to show
    tools.autoload_motions(reload=True)


def main():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    hide_other_panels()
    prepare_scene()
    if save_with_blender not in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.append(save_with_blender)
    if hasattr(bpy.app.handlers, "exit_pre") and release_lock not in bpy.app.handlers.exit_pre:
        bpy.app.handlers.exit_pre.append(release_lock)
    if not bpy.app.background:
        set_controls()
        bpy.app.timers.register(simplify_window, first_interval=0.05)
    print("AP editor ready")


main()
