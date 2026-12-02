"""Additional torso contours for compatible character rigs (originally measured on Shal outfit 018).

The layer is additive to AP_regions and AP_sculpt. The normal mesh export sends
it to the game, including the builder's existing lower-LOD transfer.
"""

import math

import bpy
import numpy as np


FIELDS = {
    # label, default, minimum, maximum, group, tooltip
    "ribcage_height": ("Ribcage height", 1.0, .85, 1.15, "Chest & ribcage", "Lengthen or shorten the chest wall within the torso"),
    "chest_wall_fullness": ("Chest-wall fullness", 0.0, -1.0, 1.0, "Chest & ribcage", "Front of the ribcage; carries attached breast tissue without inflating it"),
    "lower_rib_taper": ("Lower-rib width", 1.0, .85, 1.15, "Chest & ribcage", "Width at the base of the ribcage"),
    "hip_depth": ("Hip depth", 1.0, .80, 1.25, "Hips", "Front-to-back depth of the pelvis, with a cutoff above the rear thighs"),
    "hip_height": ("Hip contour height", 0.0, -1.0, 1.0, "Hips", "Move the upper-hip contour up or down locally"),
    "upper_hip_fullness": ("Upper-hip fullness", 0.0, -1.0, 1.0, "Hips", "Fill or narrow the upper outside of the hips"),
    "waist_width": ("Waist width", 1.0, .80, 1.20, "Waist", "Independent side-to-side waist contour"),
    "waist_depth": ("Waist depth", 1.0, .80, 1.20, "Waist", "Independent front-to-back waist contour"),
    "waist_height": ("Waist contour height", 0.0, -1.0, 1.0, "Waist", "Move the waist contour up or down without stretching the legs"),
    "upper_stomach_fullness": ("Upper-stomach fullness", 0.0, -1.0, 1.0, "Stomach", "Add or reduce volume below the lower ribs"),
    "lower_stomach_fullness": ("Lower-stomach fullness", 0.0, -1.0, 1.0, "Stomach", "Add or reduce volume above the pelvis"),
    "stomach_width": ("Stomach width", 1.0, .70, 1.30, "Stomach", "Width of the front abdominal contour"),
    "stomach_flattening": ("Stomach flattening", 0.0, 0.0, 1.0, "Stomach", "Smoothly draw in the front of the abdomen"),
}

KEY = "AP_Shal_torso"
OWNER = "ap_shal_torso_layer"
REVISION = 1
TOOLS = None
_setting = 0


def supported(scene):
    """Enable the torso layer for any editable character with compatible torso bones."""
    if TOOLS is None:
        return False
    arm = TOOLS.skeleton()
    if arm is None or not TOOLS.shaped_meshes():
        return False
    bones = arm.data.bones
    return bones.get("Hips") is not None and any(
        bones.get(name) is not None for name in ("LowerBack", "Spine", "Spine1")
    )


def torso_frames():
    """Use each character's own rest-model landmarks; breast anchors are optional."""
    lm = TOOLS.landmarks()
    frames = {"lm": lm}
    for side in ("L", "R"):
        try:
            with np.errstate(invalid="raise", divide="raise"):
                anchor = TOOLS.breast_mound(side, lm["k"])
            if anchor is not None and np.all(np.isfinite(anchor.B)):
                frames["chest_" + side] = anchor
        except (ValueError, FloatingPointError, np.linalg.LinAlgError):
            # Some rigs have no usable weighted chest rim. The torso field still works.
            pass
    return frames


def values(scene):
    return {key: float(getattr(scene, "ap_shal_torso_" + key)) for key in FIELDS}


def neutral(settings):
    return all(abs(settings[key] - spec[1]) < 1e-7 for key, spec in FIELDS.items())


def preset(scene):
    # Keep the legacy profile identifier for compatibility with existing presets and exports.
    return {"profile": "shal_018", "revision": REVISION, "values": values(scene)} if supported(scene) else None


def set_values(scene, settings=None, refresh=True):
    global _setting
    settings = settings or {}
    if not isinstance(settings, dict) or set(settings) - set(FIELDS):
        raise ValueError("Unknown torso controls")
    checked = {}
    for key, (_, default, lo, hi, _, _) in FIELDS.items():
        value = float(settings.get(key, default))
        if not math.isfinite(value) or not lo - 1e-6 <= value <= hi + 1e-6:
            raise ValueError(f"{key} must be between {lo} and {hi}")
        checked[key] = min(hi, max(lo, value))
    _setting += 1
    try:
        for key, value in checked.items():
            setattr(scene, "ap_shal_torso_" + key, value)
    finally:
        _setting -= 1
    if refresh:
        update(scene)


def apply_preset(scene, data):
    if not supported(scene):
        return
    profile = data.get("shal_torso")
    if profile and profile.get("profile") != "shal_018":
        raise ValueError("This torso preset is for another model")
    set_values(scene, profile.get("values", {}) if profile else {}, refresh=False)


def bands(P, lm):
    """All coordinates are unscaled rest-model coordinates, with Z up."""
    step = TOOLS.smoothstep
    k = lm["k"]
    z, x = P[:, 2], P[:, 0]
    h, l, s, n = (lm[name] for name in ("hips", "lowback", "spine", "neck"))
    waist = (l[2] + s[2]) * .5
    upper_abdomen = waist + .015 * k
    lower_abdomen = (h[2] + l[2]) * .5 + .012 * k
    # Interpolate the torso's original curved centre line, rather than using Y=0.
    cy = np.interp(z, [h[2], l[2], s[2], n[2]], [h[1], l[1], s[1], n[1]])
    y = P[:, 1] - cy
    support = step(h[2] - .04*k, h[2] + .005*k, z)
    support *= 1 - step(n[2] - .07*k, n[2] - .005*k, z)
    support *= 1 - step(.17*k, .245*k, np.abs(x))
    support *= 1 - step(.25*k, .34*k, np.abs(y))

    def bell(centre, radius):
        # Compact smooth bell with exact zero outside its anatomical band.
        t = np.clip(1 - ((z - centre) / radius)**2, 0, 1)
        return t*t

    return {
        "support": support, "x": x, "y": y,
        "front": step(.002*k, .055*k, -y),
        "chest": step(s[2] - .04*k, s[2] + .035*k, z)
                  * (1 - step(n[2] - .065*k, n[2] - .005*k, z)),
        "chest_centre": (s[2] + n[2])*.5,
        "lower_ribs": bell(s[2] + .01*k, .105*k),
        "hips": bell(h[2] + .025*k, .12*k),
        "upper_hips": bell(h[2] + .065*k, .10*k),
        "waist": bell(waist, max(.075*k, (s[2] - h[2])*.45)),
        "upper_stomach": bell(upper_abdomen, .10*k),
        "lower_stomach": bell(lower_abdomen, .095*k),
        "abdomen": bell((upper_abdomen + lower_abdomen)*.5,
                        max(.115*k, (upper_abdomen - lower_abdomen)*.5 + .07*k)),
    }


def chest_field(P, settings, lm):
    b = bands(P, lm)
    k = lm["k"]
    delta = np.zeros_like(P)
    delta[:, 2] = (settings["ribcage_height"] - 1) * (P[:, 2] - b["chest_centre"]) * b["chest"]
    delta[:, 1] = -.022*k * settings["chest_wall_fullness"] * b["front"] * b["chest"]
    delta[:, 0] = (settings["lower_rib_taper"] - 1) * b["x"] * b["lower_ribs"]
    return delta


def displacement(P, data, settings, frames):
    lm = frames["lm"]
    k = lm["k"]
    b = bands(P, lm)
    carrier = np.maximum(data["body_masks"]["torso"], data["body_masks"]["pelvis"])
    chest = chest_field(P, settings, lm)
    for side in ("L", "R"):
        anchor = frames.get("chest_" + side)
        if anchor is None:
            continue
        core = TOOLS.smoothstep(.15, .65, data["w"][side])
        attachment = chest_field(anchor.B[None, :], settings, lm)[0]
        chest += core[:, None] * (attachment - chest)
    delta = chest * data["body_masks"]["torso"][:, None]
    other = np.zeros_like(P)
    other[:, 1] += (settings["hip_depth"] - 1) * b["y"] * b["hips"]
    other[:, 2] += .022*k * settings["hip_height"] * b["upper_hips"]
    lateral = TOOLS.smoothstep(.015*k, .08*k, np.abs(b["x"]))
    other[:, 0] += .025*k * settings["upper_hip_fullness"] * np.sign(b["x"]) * lateral * b["upper_hips"]
    other[:, 0] += (settings["waist_width"] - 1) * b["x"] * b["waist"]
    other[:, 1] += (settings["waist_depth"] - 1) * b["y"] * b["waist"]
    other[:, 2] += .020*k * settings["waist_height"] * b["waist"]
    abdomen_side = 1 - TOOLS.smoothstep(.09*k, .17*k, np.abs(b["x"]))
    fullness = .030*k * settings["upper_stomach_fullness"] * b["upper_stomach"]
    fullness += .035*k * settings["lower_stomach_fullness"] * b["lower_stomach"]
    fullness -= .023*k * settings["stomach_flattening"] * b["abdomen"]
    other[:, 1] -= fullness * b["front"] * abdomen_side
    other[:, 0] += (settings["stomach_width"] - 1) * b["x"] * b["front"] * b["abdomen"]
    delta += other * carrier[:, None]
    # Smooth UV twins together, then reapply the boundary so it cannot spread
    # down the rear thighs or out into the arms, head, hair and neck.
    delta *= b["support"][:, None]
    delta = TOOLS.smooth_field(delta, data, iterations=4)
    delta *= (b["support"] * carrier)[:, None]
    # torso morphs keep the revision 2 centre-line rule (shape engine 3 squeezes instead)
    return TOOLS.keep_midline_r2(P, delta)


def update(scene=None):
    scene = scene or bpy.context.scene
    if _setting or not supported(scene) or not scene.ap_ready:
        return
    settings = values(scene)
    idle = neutral(settings)
    if not idle:
        for obj in TOOLS.shaped_meshes():
            TOOLS.ensure_keys(obj)
    frames = None if idle else torso_frames()
    for obj in TOOLS.shaped_meshes():
        keys = obj.data.shape_keys
        key = keys.key_blocks.get(KEY) if keys else None
        if key is not None and not obj.get(OWNER):
            raise ValueError(f"{obj.name} already has a user shape key named {KEY}; it was preserved")
        if idle and key is None:
            continue
        TOOLS.ensure_keys(obj)
        basis = obj.data.shape_keys.key_blocks["Basis"]
        if key is None:
            key = obj.shape_key_add(name=KEY, from_mix=False)
        key.relative_key = basis
        key.value = 1.0
        key.mute = False
        if idle:
            co = np.empty(len(basis.data)*3)
            basis.data.foreach_get("co", co)
        else:
            data = TOOLS.mesh_data(obj)
            P = data["base"]
            d = displacement(P, data, settings, frames)
            inv = data["inv"]
            co = ((P + d) @ inv[:3, :3].T + inv[:3, 3]).ravel()
        key.data.foreach_set("co", co)
        obj[OWNER] = REVISION
        obj.data.update()
    scene["ap_shal_torso_revision"] = REVISION


def _changed(self, context):
    if not _setting:
        update(context.scene if context else self)


class AP_OT_reset_shal_torso(bpy.types.Operator):
    bl_idname = "ap.reset_shal_torso"
    bl_label = "Reset torso morphs"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return supported(context.scene)

    def execute(self, context):
        set_values(context.scene)
        return {"FINISHED"}


def draw_controls(layout, scene):
    if not supported(scene):
        layout.label(text="No compatible torso rig in this model", icon="INFO")
        return
    for group in ("Chest & ribcage", "Hips", "Waist", "Stomach"):
        box = layout.box()
        box.label(text=group)
        col = box.column(align=True)
        for key, spec in FIELDS.items():
            if spec[4] == group:
                col.prop(scene, "ap_shal_torso_" + key, text=spec[0], slider=True)
    layout.operator("ap.reset_shal_torso", icon="LOOP_BACK")


def register(tools):
    global TOOLS
    TOOLS = tools
    for key, (label, default, lo, hi, _, description) in FIELDS.items():
        setattr(bpy.types.Scene, "ap_shal_torso_" + key, bpy.props.FloatProperty(
            name=label, description=description, default=default, min=lo, max=hi,
            precision=3, update=_changed,
        ))
    bpy.utils.register_class(AP_OT_reset_shal_torso)


def unregister():
    bpy.utils.unregister_class(AP_OT_reset_shal_torso)
    for key in FIELDS:
        delattr(bpy.types.Scene, "ap_shal_torso_" + key)
