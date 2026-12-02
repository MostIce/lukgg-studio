"""AP Mod Tools: natural body sliders, jiggle zones with motion preview, part removal and
mod export for Azur Promilia characters.

Install: Edit > Preferences > Add-ons > (v) > Install from Disk... > pick this file > enable.
Use: in the 3D view press N, open the "AP Mod" tab, click "Start shaping".

Shaping model
- Chest (the 0.9.12 growth): above the game's size the surface inflates inside the region
  the game's skin weights mark as breast (plus a soft margin), every layer at a spot by one
  shared amount (trims and frames also in one shared direction). Upward-facing surface
  grows less, the lower half fills, and the outer part droops with size: Softness sets how
  heavily, Lift fights it. Depth projects the breast, Roundness spreads the growth from the
  tip over the whole breast, Fullness moves volume between the upper and lower part,
  Spread turns the breast about its base. Size goes to 2.2 (the 0.9.12 range); with
  Larger sizes on, beyond that the 2.2 shape grows as a whole. The breasts rest on the ribs
  and hang slightly apart, and the strip between them follows. Below the game's size the
  breast shrinks.
- Butt: a balloon pushed out from inside the pelvis, so a skirt over it moves with it; the
  back of the upper thigh fills out with it. Upper moves volume up or down at any size.
  The Thighs slider leaves the buttock to the butt.
- Belly: growing, the front of the abdomen takes a side profile between the hip-line fold
  and the underbust with its mass low: the upper belly runs back to the underbust along
  the body, the flap below hangs over the fold (Softness, Sag, Apron) and meets the body
  at an angle (Crease). More skin grows below the navel than above (Navel slides the skin
  round the navel along the surface); it rests on the hips and thighs. An optional roll
  adds a crease with a small roll above it.
- Accessories below the chest (belts, ropes, bags, bows) ride on the surface they lie on,
  so the grown body never swallows them.
- Skirt length: skirt vertices follow their skirt bones as each skirt chain is scaled from
  its first bone; the mod builder scales the game's skirt bones the same way.
- Thighs/waist change girth around the bone axis; hips widen sideways.
- The displacement is smoothed over the mesh (seam-aware); skin, clothes and accessories
  lying on each other then move as one, and nothing may cross the body's centre line,
  which keeps the cleavage clean.
Results live in the shape key "AP_regions" (applied before the skeleton, like the game).

Jiggle model (the game's own chest physics, MagicaCloth2 BoneSpring). Flesh is anchored:
each zone gets a small jiggle bone under every body bone that carries its flesh (the leg's
twist/adjust bones for thighs and butt, hips and spine for the belly), and each vertex
hands part of its strongest carrier's weight to that bone's jiggle child. With no jiggle
the body moves exactly like the game's own skinning; the jiggle only adds a wobble on
top, so flesh shakes in place instead of detaching. "Impact reach" moves the point that
feels the motion further out along the carrying bone (a lever): when a foot lands and the
leg stops, that point is jolted harder, so firm flesh gets a short, strong shake along and
across the bone instead of a slow sway. In the game each zone has its own
spring component, so chest, butt, belly and thighs each have their own settings.
Per game physics step (90 per second) the point keeps its speed minus "Damping", feels
"Sway" of the body's own movement (the rest moves it rigidly), is pulled back by
"Firmness" and stays within "Max travel" of rest; "Limit" restricts one direction
(up/down, front/back or side to side). The game then shows "Strength" of the simulated
offset: the game's own physics use 20%. The preview computes exactly these steps.
Chest settings are the game's chest component, which also moves the ears. The Bust zone
adds a jiggle of its own on top of it (jiggle bones under the breast bones, or the spine
where the body has none), with its own settings and Impact reach.
"""

bl_info = {
    "name": "AP Mod Tools",
    "author": "AP-Modding",
    "version": (0, 9, 17),
    "blender": (4, 2, 0),
    "location": "3D View > Sidebar (N) > AP Mod",
    "description": "Body sliders, jiggle zones, motion preview and mod export for Azur Promilia",
    "category": "Object",
}

import datetime  # noqa: E402
import importlib.util  # noqa: E402
import glob  # noqa: E402
import json  # noqa: E402
import math  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402

import bpy  # noqa: E402
import numpy as np  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

# Use the same measured limits and character identity rules as the game builder.
_height_src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if _height_src not in sys.path:
    sys.path.insert(0, _height_src)
from ap_modding.character_height import height_limits, resolve_editor_model, character_entry  # noqa: E402
from ap_modding.proportions import (  # noqa: E402
    PROPORTIONS, normalized_proportions, neutral_proportions, model_bounds, exported_proportions,
    factor_vector,
)
from ap_modding import shape_engine  # noqa: E402
from ap_modding import preset_store  # noqa: E402

REGION_KEY = "AP_regions"
SCULPT_KEY = "AP_sculpt"
ORIG_ATTR = "ap_orig"
UP = np.array([0.0, 0.0, 1.0])
# game (Unity) space -> Blender space: x -> -x, up y -> z, forward z -> -y
C = np.array([[-1.0, 0, 0, 0], [0, 0, -1.0, 0], [0, 1.0, 0, 0], [0, 0, 0, 1.0]])
C_INV = C.T

# property -> (label, default, min, max, group, description). min..max is the slider's drag
# range; LIMITS lets typed values go further.
SLIDERS = {
    "chest_size": (
        "Size", 1.0, 0.6, 2.2, "Breasts",
        "Breast volume. 1: the game's size. For more than 2.2 turn on Larger",
    ),
    "chest_soft": (
        "Softness", 0.5, 0.0, 1.0, "Breasts",
        "How heavily the breasts hang. Firm: high and round. Soft: they droop lower and the "
        "lower part gets fuller. Strongest above the game's size",
    ),
    "chest_lift": (
        "Lift", 0.0, -1.0, 1.0, "Breasts", "Negative: heavier, hangs lower. Positive: perkier",
    ),
    "chest_shape": (
        "Depth", 1.0, 0.0, 2.0, "Breasts",
        "How far the breasts project. Low: shallow and wide. High: deep",
    ),
    "chest_round": (
        "Roundness", 0.0, -1.0, 1.0, "Breasts",
        "Negative: conical. Positive: full and round, also at the sides",
    ),
    "chest_fullness": (
        "Fullness", 0.0, -1.0, 1.0, "Breasts",
        "Negative: teardrop, fuller below. Positive: round, fuller above",
    ),
    "chest_spread": (
        "Spread", 0.0, -1.0, 1.0, "Breasts",
        "Negative: the tips point towards each other. Positive: they point outward",
    ),
    "chest_spacing": (
        "Spacing", 0.0, -1.0, 1.0, "Breasts", "Negative: closer together. Positive: apart",
    ),
    "chest_height": ("Height", 0.0, -1.0, 1.0, "Breasts", "Move both breasts up or down"),
    "butt_size": ("Size", 1.0, 0.6, 2.0, "Butt", "Buttock volume, ending at the gluteal fold"),
    "butt_upper": (
        "Upper", 0.0, -1.0, 1.0, "Butt",
        "Where the volume sits, at any size. Negative: low and heavy. Positive: full up top, "
        "a high shelf",
    ),
    "butt_lift": (
        "Lift", 0.0, -1.0, 1.0, "Butt", "Negative: heavier. Positive: rounder and higher",
    ),
    "butt_projection": (
        "Projection", 1.0, 0.65, 2.2, "Butt",
        "Back-to-front butt depth: push the rear silhouette out without widening the waist",
    ),
    "butt_width": (
        "Width", 1.0, 0.65, 1.8, "Butt",
        "Width of the buttocks at the back; separate from overall hip width",
    ),
    "butt_roundness": (
        "Roundness", 0.0, 0.0, 1.0, "Butt",
        "Fill the outer and middle curves into a fuller rounded silhouette",
    ),
    "butt_upper_fullness": (
        "Upper fullness", 0.0, -1.0, 1.0, "Butt",
        "Add or reduce fullness above the centre of each buttock",
    ),
    "butt_lower_fullness": (
        "Lower fullness", 0.0, -1.0, 1.0, "Butt",
        "Fill the lower curve, fading out at the butt-to-thigh transition",
    ),
    "butt_outer_fullness": (
        "Outer fullness", 0.0, -1.0, 1.0, "Butt",
        "Round out the side of the buttocks, with a soft transition into the hips",
    ),
    "ribcage_width": (
        "Ribcage width", 1.0, 0.8, 1.4, "Chest & ribcage",
        "Widen the torso below the shoulders; breast attachments follow without inflation",
    ),
    "ribcage_depth": (
        "Ribcage depth", 1.0, 0.75, 1.45, "Chest & ribcage",
        "Thicken the ribcage front-to-back while preserving breast projection from its wall",
    ),
    "upper_chest_width": (
        "Upper chest width", 1.0, 0.8, 1.35, "Chest & ribcage",
        "Widen the upper torso near the collarbones, fading before the neck and arms",
    ),
    "upper_chest_fullness": (
        "Upper chest fullness", 0.0, -1.0, 1.0, "Chest & ribcage",
        "Fill the upper chest wall beneath the collarbones; not breast volume",
    ),
    "upper_back_fullness": (
        "Upper back fullness", 0.0, -1.0, 1.0, "Chest & ribcage",
        "Add or reduce upper-back depth within the ribcage region",
    ),
    "hips": ("Hip width", 1.0, 0.7, 2.0, "Body", "Pelvis width"),
    "thighs": ("Size", 1.0, 0.7, 2.0, "Thighs", "Overall thigh girth"),
    "thigh_width": ("Width", 1.0, 0.7, 1.6, "Thighs", "Side-to-side thigh width"),
    "thigh_depth": ("Depth", 1.0, 0.7, 1.6, "Thighs", "Front-to-back thigh depth"),
    "thigh_front_fullness": (
        "Front fullness", 0.0, -0.75, 1.0, "Thighs", "Fill or flatten the front of the thigh",
    ),
    "thigh_back_fullness": (
        "Back fullness", 0.0, -0.75, 1.0, "Thighs", "Fill or flatten the back of the thigh independently",
    ),
    "thigh_inner_fullness": (
        "Inner fullness", 0.0, -0.75, 1.0, "Thighs", "Fullness on the inside of each thigh",
    ),
    "thigh_outer_fullness": (
        "Outer fullness", 0.0, -0.75, 1.0, "Thighs", "Fullness along the outside of each thigh",
    ),
    "calf_size": ("Calf size", 1.0, 0.7, 1.6, "Lower legs", "Overall calf girth"),
    "leg_thickness": (
        "Leg thickness", 1.0, 0.7, 1.6, "Lower legs", "Overall leg girth from upper thigh to lower leg",
    ),
    "calf_width": ("Calf width", 1.0, 0.7, 1.6, "Lower legs", "Side-to-side calf width"),
    "calf_depth": ("Calf depth", 1.0, 0.7, 1.6, "Lower legs", "Front-to-back calf depth"),
    "knee_size": ("Knee size", 1.0, 0.8, 1.3, "Lower legs", "Width and depth around the knee"),
    "ankle_size": ("Ankle size", 1.0, 0.8, 1.35, "Lower legs", "Ankle thickness, fading before the foot"),
    "arm_thickness": ("Arm thickness", 1.0, 0.7, 1.65, "Arms", "Overall upper-arm and forearm girth"),
    "upper_arm_thickness": (
        "Upper arm thickness", 1.0, 0.7, 1.65, "Arms", "Girth between shoulder and elbow",
    ),
    "forearm_thickness": (
        "Forearm thickness", 1.0, 0.7, 1.65, "Arms", "Girth between elbow and wrist",
    ),
    "waist": ("Waist", 1.0, 0.6, 1.6, "Body", "Waist girth"),
    "body_fullness": (
        "Overall fullness", 0.0, -1.0, 1.0, "Overall",
        "Mesh: leaner or fuller flesh over the torso, arms and legs together (clothes follow). "
        "Overall width/depth under Proportions scale the rig instead",
    ),
    "neck_thickness": (
        "Neck thickness", 1.0, 0.8, 1.35, "Neck",
        "Mesh: neck girth; the head and collar stay. Neck size under Proportions scales the "
        "neck bone (length and size) instead",
    ),
    "neck_width": ("Neck width", 1.0, 0.8, 1.35, "Neck", "Mesh: side-to-side neck width"),
    # Batch D correction: Studio's original belly controls (1.3 labels and slider ranges; typed
    # values keep the wider LIMITS so edits made with larger values load unchanged).
    "belly": ("Size", 1.0, 0.7, 2.0, "Belly", "Belly roundness"),
    "belly_soft": (
        "Softness", 0.4, 0.0, 1.0, "Belly",
        "How much the weight settles, at the same volume. Firm: high and round. Soft: sits "
        "lower and hangs further over the fold",
    ),
    "belly_apron": (
        "Apron", 0.3, 0.0, 1.0, "Belly",
        "A flap of fat below the navel that hangs over the fold. 0: none. 1: a long apron",
    ),
    "belly_crease": (
        "Crease", 0.5, 0.0, 1.0, "Belly",
        "How sharply the apron folds against the body. Low: open and rounded. High: a "
        "tight fold, the apron lies flat on the body below it",
    ),
    "belly_navel": (
        "Navel", 0.0, -1.0, 1.0, "Belly",
        "Moves the navel down towards the apron or up; the belly keeps its shape. Shows on a "
        "grown belly",
    ),
    "belly_sag": (
        "Sag", 0.0, -1.0, 1.0, "Belly",
        "Negative: high and round. Positive: heavier, sits lower",
    ),
    "belly_width": ("Width", 1.0, 0.6, 1.6, "Belly", "Narrow or wide belly"),
    "belly_height": ("Height", 0.0, -1.0, 1.0, "Belly", "Move the belly up or down"),
    "belly_hipline": (
        "Fold height", 0.0, -1.0, 1.0, "Belly",
        "Where the apron fold sits: the line the belly hangs over",
    ),
    "belly_fold": ("Fat fold", 0.0, 0.0, 1.0, "Belly", "A soft crease with a small roll above"),
    "belly_fold_height": ("Fold height", 0.0, -1.0, 1.0, "Belly", "Where the fold sits"),
    "skirt_length": (
        "Skirt length", 1.0, 0.4, 1.6, "Clothes",
        "Shorter or longer skirt. In the game the skirt's physics bones change with it",
    ),
}
# How far typed values may go, where that is beyond the slider's range (upstream 0.9.17's
# limits; Studio's butt keeps a smaller one because its shape stops at the gluteal fold).
LIMITS = {
    "chest_size": (0.6, 6.0),  # beyond 2.2 only with Larger sizes on
    "chest_shape": (0.0, 3.0),
    "butt_size": (0.5, 3.0),
    "hips": (0.5, 2.5),
    "thighs": (0.5, 2.5),
    "waist": (0.5, 2.0),
    "belly": (0.5, 6.0),
    "belly_width": (0.5, 2.5),
}
# Upstream 0.9.17 renames (old key -> new key, new = 1 - old). Neither old key was in a
# released upstream or Studio version; presets and edits that carry one still migrate.
RENAMED = shape_engine.RENAMED
GROUPS = ("Butt", "Thighs", "Lower legs", "Arms", "Chest & ribcage", "Breasts", "Belly", "Body", "Overall", "Neck",
          "Clothes")
BUTT_SLIDERS = (
    "butt_upper", "butt_projection", "butt_width", "butt_roundness", "butt_upper_fullness",
    "butt_lower_fullness", "butt_outer_fullness",
)
TORSO_SLIDERS = (
    "ribcage_width", "ribcage_depth",
    "upper_chest_width", "upper_chest_fullness", "upper_back_fullness",
)
LEG_SLIDERS = (
    "thigh_width", "thigh_depth", "thigh_front_fullness", "thigh_back_fullness",
    "thigh_inner_fullness", "thigh_outer_fullness", "calf_size", "calf_width",
    "calf_depth", "knee_size", "ankle_size", "leg_thickness",
)
ARM_SLIDERS = ("arm_thickness", "upper_arm_thickness", "forearm_thickness")
NECK_SLIDERS = ("neck_thickness", "neck_width")
EXPANDED_SLIDERS = BUTT_SLIDERS + TORSO_SLIDERS + LEG_SLIDERS + ARM_SLIDERS
# Shape engine 3 (Studio 1.4): upstream 0.9.17's layered chest, belly redesign, soft tissue
# and accessory carrying on top of Studio's region engine (revision 2).
SHAPE_ENGINE_REVISION = shape_engine.REVISION
# Controls new in shape engine 3. A saved edit exports them only when they differ from their
# default, so an unchanged edit keeps exactly the build inputs it had before.
ENGINE3_SLIDERS = shape_engine.ENGINE3_KEYS
# Components whose shapes changed in shape engine 3. An edit made before keeps the earlier
# (revision 2) shapes of a component until one of that component's sliders moves, or until
# the user upgrades it; "layers" (layered skin/clothes, accessories riding on the body)
# follows whichever of the others is upgraded first. See legacy_parts().
ENGINE_PARTS = {
    "chest": tuple(k for k, spec in SLIDERS.items() if spec[4] == "Breasts"),
    "belly": tuple(k for k, spec in SLIDERS.items() if spec[4] == "Belly"),
}
LEGACY_PARTS = shape_engine.LEGACY_PARTS
LEGACY_KEY = "ap_shape_legacy"  # scene: comma-separated parts kept at revision 2
# Batch D correction: the 0.9.17 belly controls are not drawn (their values stay in the data).
HIDDEN_SLIDERS = shape_engine.RETIRED_KEYS

# zone -> (label, sides, parent bone pattern)
ZONES = {
    "bust": ("Bust", ("L", "R"), "Spine1"),  # extra chest jiggle on top of the game's own
    "butt": ("Butt", ("L", "R"), "Hips"),
    "belly": ("Belly", ("C",), "LowerBack"),
    "thighs": ("Thighs", ("L", "R"), "{side}UpLeg"),
}
SIDE_NAME = {"L": "Left", "R": "Right", "C": ""}

# physics setting -> (label, min, max, game field, description)
PHYSICS = {
    "spring": (
        "Firmness",
        0.005,
        0.4,
        "springPower",
        "How strongly the jiggle point is pulled back to rest. Lower = looser, slower bounce",
    ),
    "damping": (
        "Damping",
        0.0,
        0.6,
        "damping",
        "Speed lost per physics step. The game's chest uses 0.3: one soft sway, no bounce. "
        "0.05-0.1 bounces a few times, 0 never settles",
    ),
    "travel": (
        "Max travel",
        0.01,
        0.3,
        "limitDistance",
        "Furthest the jiggle point may move away from rest, in metres",
    ),
    "sway": (
        "Sway",
        0.0,
        1.0,
        "localInertia",
        "How much of the body's own movement is felt. The game's chest uses 0.1",
    ),
    "strength": (
        "Strength",
        0.05,
        1.0,
        "blendWeight",
        "How much of the simulated movement is shown. The game's own physics show 20%",
    ),
    "limit": (
        "Limit",
        0.0,
        1.0,
        "normalLimitRatio",
        "Travel allowed in the limited direction, compared to Max travel. Lower = little "
        "movement that way (e.g. thighs barely bounce up and down)",
    ),
    "gravity": ("Gravity", 0.0, 5.0, "gravity", "Downward pull on the jiggle point"),
    "reach": (
        "Impact reach",
        1.0,
        8.0,
        None,  # Blender only: where the jiggle bones sit
        "Moves the point that feels the motion further out along the bone. Higher = each "
        "footstep or stop hits harder, for a short strong shake (use with high Firmness)",
    ),
    "bounce": (
        "Up/down shake",
        0.0,
        1.0,
        None,  # Blender only: moves the thigh's jiggle point in front of the bone
        "Adds an up-and-down bounce to the thigh shake (visible from the front). "
        "0 = only front/back and sideways",
    ),
}
PHYSICS_PARTS = ("chest", "bust", "butt", "belly", "thighs")
PHYSICS_PART_NUMBERS = {"chest": 0, "butt": 1, "belly": 2, "thighs": 3, "bust": 4}
CHEST_KEYS = tuple(k for k in PHYSICS if k not in ("limit", "reach", "bounce"))  # game's own bones
# limited direction -> (Blender direction, label, description)
LIMIT_AXES = {
    "UPDOWN": ((0.0, 0.0, 1.0), "Up/down", "Limit movement along the body's length"),
    "FRONTBACK": ((0.0, 1.0, 0.0), "Front/back", "Limit movement in and out of the body"),
    "SIDE": ((1.0, 0.0, 0.0), "Side to side", "Limit sideways movement"),
}
PART_AXIS = {
    "chest": "UPDOWN",
    "bust": "UPDOWN",
    "butt": "FRONTBACK",
    "belly": "UPDOWN",
    "thighs": "UPDOWN",
}
GAME_CHEST = {
    "spring": 0.04,
    "damping": 0.3,
    "travel": 0.10,
    "sway": 0.1,
    "strength": 0.2,
    "limit": 1.0,
    "gravity": 0.0,
    "reach": 1.0,
    "bounce": 0.0,
}
PART_DEFAULTS = {
    "chest": GAME_CHEST,
    # on top of the game's chest physics: a short bounce when a foot lands or the body stops
    "bust": {
        "spring": 0.2,
        "damping": 0.15,
        "travel": 0.04,
        "sway": 0.6,
        "strength": 0.8,
        "limit": 1.0,
        "gravity": 0.0,
        "reach": 3.0,
        "bounce": 0.0,
    },
    # firm muscle: short strong shake on impacts, no swaying (front/back limited)
    "butt": {
        "spring": 0.3,
        "damping": 0.12,
        "travel": 0.05,
        "sway": 1.0,
        "strength": 1.0,
        "limit": 0.5,
        "gravity": 0.0,
        "reach": 4.0,
        "bounce": 0.0,
    },
    "belly": {
        "spring": 0.12,
        "damping": 0.15,
        "travel": 0.03,
        "sway": 0.6,
        "strength": 0.7,
        "limit": 0.7,
        "gravity": 0.0,
        "reach": 1.0,
        "bounce": 0.0,
    },
    # flesh on a bone: shakes along and across the thigh when the foot lands
    "thighs": {
        "spring": 0.18,
        "damping": 0.2,
        "travel": 0.05,
        "sway": 1.0,
        "strength": 1.0,
        "limit": 1.0,
        "gravity": 0.0,
        "reach": 5.0,
        "bounce": 0.6,
    },
}
# very visible, for checking in the game that a part moves at all (Up/down is kept)
STRONG_TEST = {
    "spring": 0.03,
    "damping": 0.03,
    "travel": 0.15,
    "sway": 1.0,
    "strength": 1.0,
    "gravity": 0.0,
}
MESH_REGISTRY = "ap_known_meshes"  # scene property: every game mesh seen (JSON)

_cache: dict = {}
_capabilities: dict | None = None
_motions: dict = {}
_motion_items: list = []
_updating_sliders = 0


# =========================================================================== helpers
_torso_api = None


def torso_api():
    global _torso_api
    if _torso_api is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ap_shal_torso.py")
        spec = importlib.util.spec_from_file_location("ap_shal_torso", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _torso_api = module
    return _torso_api


_body_repair_api = None


def body_repair_api():
    global _body_repair_api
    if _body_repair_api is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ap_body_repair.py")
        spec = importlib.util.spec_from_file_location("ap_body_repair", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _body_repair_api = module
    return _body_repair_api


def skeleton():
    return next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)


def game_meshes():
    return [o for o in bpy.data.objects if o.type == "MESH" and "ap_mesh_name" in o]


# Whole-character height stays separate from mesh deformation: the same scale is
# exported for the game prefab, while all shape/export math uses unscaled model space.
HEIGHT_ROOT = "AP_CharacterHeight"


def height_root(obj=None):
    if obj is not None:
        parent = obj.parent
        while parent is not None:
            if parent.get("ap_character_height_root"):
                return parent
            parent = parent.parent
        return None
    return next((o for o in bpy.context.scene.objects if o.get("ap_character_height_root")), None)


def model_matrix(obj):
    root = height_root(obj)
    return root.matrix_world.inverted_safe() @ obj.matrix_world if root else obj.matrix_world.copy()


def height_preview_scale():
    root = height_root()
    return float(root.scale.z) if root else 1.0


_preview_game = False  # the client baseline, read once per editor session


def repair_proportion_preview_skinning():
    """Restore original game weights omitted by the library's glTF skin importer. The weights are
    extracted from the user's own game when the outfit is exported (ap_modding.preview_bindings)
    and re-read on every call, so a backfill made by another process is used. Records stamped for
    another client are ignored; a mesh without a usable record keeps its exported state."""
    global _preview_game
    from ap_modding import preview_bindings
    if _preview_game is False:
        _preview_game = preview_bindings.current_game()
    _preview_skin_bindings = preview_bindings.load(game=_preview_game)
    arm = skeleton()
    for obj in game_meshes():
        if any(m.type == "ARMATURE" for m in obj.modifiers):
            continue
        identity = obj["ap_part"] + "|" + obj["ap_mesh_name"]
        entry = _preview_skin_bindings["index"].get(identity)
        if entry is None:
            continue
        prefix = entry["prefix"]
        slots = _preview_skin_bindings[prefix + "_slots"]
        weights = _preview_skin_bindings[prefix + "_weights"]
        if len(slots) != len(obj.data.vertices):
            print(f"LUK.GG: {obj.name}: the recorded original weights do not match this mesh "
                  f"({len(slots)} vs {len(obj.data.vertices)} vertices); left as exported")
            continue
        names = [str(n) for n in _preview_skin_bindings[prefix + "_names"]]
        resolved = []
        used_slots = set(int(index) for index in slots[weights > 1e-7])
        for slot, name in enumerate(names):
            if slot not in used_slots:
                resolved.append(None)
                continue
            original_name = name
            visited = set()
            while name is not None and name not in arm.data.bones and name not in visited:
                visited.add(name)
                name = entry["parents"].get(name)
                if name is None:
                    break
            if name is None or name not in arm.data.bones:
                raise ValueError(f"{obj.name}: original skin bone {original_name} is unavailable in the preview rig")
            resolved.append(name)
        groups = {name: obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
                  for name in set(resolved) if name is not None}
        for i in range(len(slots)):
            for index, weight in zip(slots[i], weights[i]):
                if weight > 1e-7:
                    groups[resolved[int(index)]].add([i], float(weight), "ADD")
        modifier = obj.modifiers.new("AP original game skin", "ARMATURE")
        modifier.object = arm
        modifier.use_deform_preserve_volume = False
        obj["ap_proportion_skin_repaired"] = True
        ensure_keys(obj)


def prepare_height(scene, character_id="", skin="", hints=()):
    try:
        model = resolve_editor_model(
            [o["ap_part"] for o in game_meshes()],
            character_id=character_id or scene.get("ap_height_character_id", ""),
            skin=skin or scene.get("ap_height_skin", ""),
            hints=(*hints, bpy.data.filepath, bpy.path.abspath(scene.ap_motion_dir)),
        )
    except ValueError as exc:
        scene["ap_height_error"] = str(exc)
        return False
    scene["ap_height_character_id"] = model["id"]
    scene["ap_height_skin"] = model["skin"]
    scene['ap_height_prefab'] = model.get('prefab','')
    scene["ap_height_native"] = float(model["height"])
    scene["ap_height_error"] = ""
    repair_proportion_preview_skinning()
    lo, hi = height_limits()
    scene["ap_height_value"] = min(hi, max(lo, float(scene.get("ap_height_value", model["height"]))))
    root = height_root()
    if root is None:
        root = bpy.data.objects.new(HEIGHT_ROOT, None)
        scene.collection.objects.link(root)
        root["ap_character_height_root"] = True
        root.empty_display_type = "PLAIN_AXES"
        root.empty_display_size = 0.1
        parents = set()
        for obj in [skeleton(), *game_meshes()]:
            if obj is None:
                continue
            while obj.parent is not None:
                obj = obj.parent
            parents.add(obj)
        for obj in parents:
            world = obj.matrix_world.copy()
            obj.parent = root
            obj.matrix_parent_inverse = Matrix.Identity(4)
            obj.matrix_world = world
    apply_height_preview(scene)
    return True


_proportion_cache = {}
_updating_proportions = 0


def proportion_values(scene):
    return normalized_proportions({key: getattr(scene, f"ap_prop_{key}") for key in PROPORTIONS})


def preview_proportion_model():
    arm = skeleton()
    mw = np.array(model_matrix(arm))
    worlds = {b.name: mw @ np.array(b.matrix_local) for b in arm.data.bones}
    parents = {b.name: b.parent.name if b.parent else None for b in arm.data.bones}
    meshes = []
    for obj in game_meshes():
        pos = np.empty(len(obj.data.vertices) * 3, dtype=np.float64)
        if ORIG_ATTR in obj.data.attributes:
            obj.data.attributes[ORIG_ATTR].data.foreach_get("vector", pos)
        elif obj.data.shape_keys:
            obj.data.shape_keys.key_blocks["Basis"].data.foreach_get("co", pos)
        else:
            obj.data.vertices.foreach_get("co", pos)
        matrix = np.array(model_matrix(obj))
        pos = pos.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
        if any(m.type == "ARMATURE" for m in obj.modifiers):
            names, slots, weights = weight_backup(obj)
        else:
            names, slots, weights = [], np.zeros((len(pos), 0), int), np.zeros((len(pos), 0))
        meshes.append((pos, names, slots, weights))
    return worlds, parents, meshes, {}


def preview_proportion_bounds(scene, values):
    signature = (bpy.data.filepath, scene.get("ap_height_character_id"), scene.get("ap_height_skin"),
                 tuple((k, round(v, 7)) for k, v in values.items()),
                 tuple((o.name, len(o.data.vertices)) for o in game_meshes()))
    if _proportion_cache.get("signature") != signature:
        low, high, factors = model_bounds(preview_proportion_model(), values, convention="blender")
        _proportion_cache.clear()
        _proportion_cache.update(signature=signature, low=low, high=high, factors=factors)
    return _proportion_cache["low"], _proportion_cache["high"], _proportion_cache["factors"]


def ensure_proportion_constraints(factors):
    arm, root = skeleton(), height_root()
    helpers = {o.get("ap_prop_bone"): o for o in bpy.context.scene.objects
               if o.get("ap_proportion_helper") and o.get("ap_prop_owner") == arm.name}
    for bone in arm.pose.bones:
        ours = [c for c in bone.constraints if c.type == "COPY_SCALE" and c.target is not None
                and c.target.get("ap_proportion_helper")]
        if bone.name not in factors:
            for constraint in ours:
                bone.constraints.remove(constraint)
            continue
        helper = helpers.get(bone.name)
        if helper is None:
            helper = bpy.data.objects.new("AP_Proportion_" + bone.name, None)
            bpy.context.scene.collection.objects.link(helper)
            helper.parent = root
            helper["ap_proportion_helper"] = True
            helper["ap_prop_owner"] = arm.name
            helper["ap_prop_bone"] = bone.name
            helper.hide_render = True
            helper.empty_display_size = 0.02
            helper.hide_set(True)
        helper.scale = factor_vector(factors[bone.name])  # per axis for Head width/depth
        constraint = ours[0] if ours else bone.constraints.new("COPY_SCALE")
        constraint.name = "AP Proportions"
        constraint.target = helper
        constraint.owner_space = "LOCAL"
        constraint.target_space = "LOCAL"
        constraint.use_offset = True
        constraint.use_add = False
        constraint.use_x = constraint.use_y = constraint.use_z = True
        for duplicate in ours[1:]:
            bone.constraints.remove(duplicate)
    for name, helper in helpers.items():
        if name not in factors:
            bpy.data.objects.remove(helper, do_unlink=True)


def head_shape_supported():
    """Whether this rig's head bone is aligned well enough for Head width/depth (the builder uses
    the same check, proportions.head_axes, on the game rig)."""
    from ap_modding.proportions import head_axes
    arm = skeleton()
    bone = arm.data.bones.get("Head") if arm else None
    if bone is None:
        return False
    try:
        head_axes(np.array(model_matrix(arm)) @ np.array(bone.matrix_local), "blender")
    except ValueError:
        return False
    return True


def _supported_values(scene, values):
    """Requested proportions with Head width/depth reset where the rig cannot take them."""
    values = normalized_proportions(values)
    if any(abs(values[k] - 1.0) > 1e-7 for k in ("head_width", "head_depth")) and not head_shape_supported():
        print("AP: Head width/depth are not available for this rig; they stay at 1")
        values = {**values, "head_width": 1.0, "head_depth": 1.0}
    return values


def _proportion_update(self, context):
    if not _updating_proportions:
        current = proportion_values(self)
        allowed = _supported_values(self, current)
        if allowed != current:
            set_proportion_values(self, allowed)  # (also refreshes the preview)
            return
        apply_height_preview(self)


def set_proportion_values(scene, values):
    global _updating_proportions
    values = _supported_values(scene, values)
    _updating_proportions += 1
    try:
        for key, value in values.items():
            setattr(scene, f"ap_prop_{key}", value)
    finally:
        _updating_proportions -= 1
    apply_height_preview(scene)


class AP_OT_reset_proportions(bpy.types.Operator):
    bl_idname = "ap.reset_proportions"
    bl_label = "Reset proportions"
    bl_description = "Restore original proportions while keeping the selected height"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        set_proportion_values(context.scene, {})
        return {"FINISHED"}


class AP_OT_reset_proportion(bpy.types.Operator):
    bl_idname = "ap.reset_proportion"
    bl_label = "Reset"
    bl_description = "Set only this proportion back to the original (height and the others stay)"
    bl_options = {"REGISTER", "UNDO"}

    key: bpy.props.StringProperty()

    def execute(self, context):
        if self.key not in PROPORTIONS:
            self.report({"ERROR"}, "Unknown proportion control")
            return {"CANCELLED"}
        values = proportion_values(context.scene)
        values[self.key] = 1.0
        set_proportion_values(context.scene, values)
        return {"FINISHED"}


class AP_OT_reset_height(bpy.types.Operator):
    bl_idname = "ap.reset_height"
    bl_label = "Reset height"
    bl_description = "Set the height back to this outfit's original (proportions stay)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        if not scene.get("ap_height_native"):
            return {"CANCELLED"}
        scene.ap_height = scene["ap_height_native"]
        return {"FINISHED"}


class AP_OT_reset_rig(bpy.types.Operator):
    bl_idname = "ap.reset_rig"
    bl_label = "Reset height and proportions"
    bl_description = "Set the height and every proportion back to the original (body shape, clothes and jiggle stay)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        set_proportion_values(scene, {})
        if scene.get("ap_height_native"):
            scene.ap_height = scene["ap_height_native"]
        return {"FINISHED"}


def draw_proportion_controls(layout, scene):
    if not scene.get("ap_height_character_id") or scene.get("ap_height_error"):
        layout.label(text="Open the character from its launcher page", icon="INFO")
        return
    col = layout.column(align=True)
    head_ok = head_shape_supported()
    for key, (label, _, _, _) in PROPORTIONS.items():
        if key in ("head_width", "head_depth") and not head_ok:
            continue  # this rig's head bone is not aligned with the face
        row = col.row(align=True)
        row.prop(scene, f"ap_prop_{key}", text=label, slider=True)
        sub = row.row(align=True)
        sub.enabled = abs(getattr(scene, f"ap_prop_{key}") - 1.0) > 1e-6
        sub.operator("ap.reset_proportion", text="", icon="LOOP_BACK").key = key
    layout.label(text="Selected height stays fixed")
    layout.label(text="Child regions keep their own size")
    layout.label(text="Head width and depth add to Head size")
    row = layout.row(align=True)
    row.operator("ap.reset_proportions", text="Reset proportions", icon="LOOP_BACK")
    row.operator("ap.reset_rig", text="Reset height too", icon="LOOP_BACK")


def apply_height_preview(scene):
    root = height_root()
    native = float(scene.get("ap_height_native", 0.0))
    if root is None or native <= 0:
        return
    values = proportion_values(scene)
    original_floor = character_entry(scene["ap_height_character_id"], scene["ap_height_skin"])["floor"]
    if neutral_proportions(values):
        span, proportioned_floor, factors = native, original_floor, {}
    else:
        low, high, factors = preview_proportion_bounds(scene, values)
        span = float(high[2] - low[2])
        proportioned_floor = float(low[2])
    ensure_proportion_constraints(factors)
    scale = float(scene.get("ap_height_value", native)) / span
    root.scale = (scale * values["body_width"], scale * values["body_depth"], scale)
    root.location.z = original_floor - proportioned_floor * scale
    scene["ap_proportioned_height"] = span
    bpy.context.view_layer.update()


def _height_get(scene):
    return float(scene.get("ap_height_value", scene.get("ap_height_native", 1.7)))


def _height_set(scene, value):
    lo, hi = height_limits()
    scene["ap_height_value"] = min(hi, max(lo, float(value)))
    apply_height_preview(scene)


def height_manifest(scene):
    if scene.get("ap_height_error") or not scene.get("ap_height_character_id"):
        return None
    native = float(scene["ap_height_native"])
    return {**({'prefab':scene['ap_height_prefab']}if scene.get('ap_height_prefab')else{}),"version": 2, "character_id": scene["ap_height_character_id"],
            "skin": scene["ap_height_skin"], "height": float(scene.ap_height),
            "source_height": native, "scale": float(scene.ap_height) / native,
            "proportions": exported_proportions(proportion_values(scene)),
            "proportioned_height": float(scene.get("ap_proportioned_height", native))}


def draw_height_controls(layout, scene):
    if scene.get("ap_height_error") or not scene.get("ap_height_character_id"):
        layout.label(text="Open the character from its launcher page", icon="INFO")
        return
    row = layout.row(align=True)
    row.prop(scene, "ap_height", text="Height", slider=True)
    sub = row.row(align=True)
    sub.enabled = abs(float(scene.ap_height) - float(scene["ap_height_native"])) > 1e-6
    sub.operator("ap.reset_height", text="", icon="LOOP_BACK")
    row = layout.row(align=True)
    for kind, label in (("MIN", "Shortest"), ("NATIVE", "Original"), ("MAX", "Tallest")):
        row.operator("ap.height_preset", text=label).kind = kind
    scale = float(scene.ap_height) / float(scene["ap_height_native"])
    layout.label(text=f"Original: {scene['ap_height_native']:.3f} | Scale: {scale:.3f}x")
    layout.label(text="Height stays fixed as proportions change")
    layout.label(text="In game: applies across this character's outfits")
    layout.label(text="Save, then Start to apply in game")


class AP_OT_height_preset(bpy.types.Operator):
    bl_idname = "ap.height_preset"
    bl_label = "Set character height"
    bl_options = {"REGISTER", "UNDO"}
    kind: bpy.props.EnumProperty(items=[("MIN", "Shortest", "Shortest measured playable model"),
                                       ("NATIVE", "Original", "This outfit's original model height"),
                                       ("MAX", "Tallest", "Tallest measured playable model")])

    def execute(self, context):
        scene = context.scene
        if not scene.get("ap_height_native"):
            return {"CANCELLED"}
        lo, hi = height_limits()
        scene.ap_height = {"MIN": lo, "NATIVE": scene["ap_height_native"], "MAX": hi}[self.kind]
        return {"FINISHED"}


def shaped_meshes():
    return [o for o in game_meshes() if not o.get("ap_proportion_skin_repaired")
            and any(m.type == "ARMATURE" for m in o.modifiers)]


def bone_head(arm, name):
    bone = arm.data.bones.get(name)
    return np.array(model_matrix(arm) @ bone.head_local) if bone else None


def smoothstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def unit(v):
    return v / (np.linalg.norm(v) + 1e-12)


def mesh_identity(obj):
    """What the geometry caches belong to: a mesh replaced under the same name (a deleted and
    re-imported part, a recreated body repair) is a different mesh."""
    return (obj.name, getattr(obj.data, "session_uid", id(obj.data)), obj.data.name, len(obj.data.vertices),
            has_bust_zone(obj))


def has_bust_zone(obj):
    return any(g.name.startswith("AP_Bust_") for g in obj.vertex_groups)


def breast_weights(obj, n):
    """Breast weights per side from the game's original skin weights. Jiggle zones (the
    Bust zone takes weight from the breast groups) rewrite the live vertex groups; the
    originals are stored on the mesh (weight_backup), so shaping and the breast frames read
    the same weights in every session, with or without zones."""
    out = {}
    # Only a Bust zone moves weight off the breast groups; without one the live groups are the
    # originals (read exactly as 1.3 did, so saved edits keep byte-identical results).
    stored = has_bust_zone(obj) and W0_NAMES in obj and obj.data.attributes.get("ap_w0_g0") is not None
    if stored:
        names = json.loads(obj[W0_NAMES])
        idx = np.zeros((n, W0_SLOTS), dtype=np.int32)
        wts = np.zeros((n, W0_SLOTS), dtype=np.float32)
        for k in range(W0_SLOTS):
            col_i = np.empty(n, dtype=np.int32)
            col_w = np.empty(n, dtype=np.float32)
            obj.data.attributes[f"ap_w0_g{k}"].data.foreach_get("value", col_i)
            obj.data.attributes[f"ap_w0_w{k}"].data.foreach_get("value", col_w)
            idx[:, k], wts[:, k] = col_i, col_w
    for side, wanted in (
        ("L", ("LeftInnerBreast", "LeftOuterBreast")),
        ("R", ("RightInnerBreast", "RightOuterBreast")),
    ):
        w = np.zeros(n)
        if stored:
            hit = np.array([name in wanted for name in names] + [False])
            safe = np.where((idx >= 0) & (idx < len(names)), idx, len(names))
            # float64 sums, as the vertex-group path adds them (unchanged saves stay byte-stable)
            w = (wts.astype(np.float64) * hit[safe]).sum(axis=1)
        else:
            groups = {obj.vertex_groups[g].index for g in wanted if g in obj.vertex_groups}
            if groups:
                for v in obj.data.vertices:
                    for g in v.groups:
                        if g.group in groups:
                            w[v.index] += g.weight
        out[side] = np.clip(w, 0, 1)
    return out


def mesh_data(obj):
    """Cached rest positions/normals (world), seam groups, edges and breast weights."""
    n = len(obj.data.vertices)
    ident = mesh_identity(obj)
    entry = _cache.get(obj.name)
    if entry and entry["n"] == n and entry.get("ident") == ident:
        return entry
    key = obj.data.shape_keys.key_blocks["Basis"]
    co = np.empty(n * 3)
    key.data.foreach_get("co", co)
    m = np.array(model_matrix(obj))
    base = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    nrm = np.empty(n * 3)
    obj.data.vertices.foreach_get("normal", nrm)
    nrm = nrm.reshape(-1, 3) @ m[:3, :3].T
    # vertices split at UV seams share a position: treat them as one so nothing cracks
    _, group = np.unique(np.round(base, 5), axis=0, return_inverse=True)
    group = group.ravel()
    ngroups = int(group.max()) + 1
    summed = np.zeros((ngroups, 3))
    np.add.at(summed, group, nrm)
    nrm = summed[group]
    nrm /= np.linalg.norm(nrm, axis=1, keepdims=True) + 1e-12
    edges = np.empty(len(obj.data.edges) * 2, dtype=np.int64)
    obj.data.edges.foreach_get("vertices", edges)
    gedges = group[edges.reshape(-1, 2)]
    gedges = gedges[gedges[:, 0] != gedges[:, 1]]
    gedges = np.unique(np.sort(gedges, axis=1), axis=0) if len(gedges) else gedges
    weights = breast_weights(obj, n)
    entry = {
        "n": n,
        "ident": ident,
        "part": obj.get("ap_part", ""),
        "base": base,
        "nrm": nrm,
        "group": group,
        "ngroups": ngroups,
        "gedges": gedges,
        "w": weights,
        "body_masks": body_carrier_masks(obj),
        "inv": np.array(model_matrix(obj).inverted()),
    }
    _cache[obj.name] = entry
    return entry


def body_carrier_masks(obj):
    """Anatomical influence masks; keep new controls off hair, face and limbs.

    Outfit and jiggle bones inherit the nearest body carrier. The same smooth
    spatial field is used for skin and garments so adjacent layers follow.
    """
    arm = skeleton()
    allowed = {
        "pelvis": {"Hips", "LeftUpLeg", "RightUpLeg"},
        "torso": {"LowerBack", "Spine", "Spine1", "LeftShoulder", "RightShoulder",
                  "LeftInnerBreast", "RightInnerBreast", "LeftOuterBreast", "RightOuterBreast"},
        "legs": {"LeftUpLeg", "RightUpLeg", "LeftLeg", "RightLeg", "LeftFoot", "RightFoot"},
        "arms": {"LeftArm", "RightArm", "LeftForeArm", "RightForeArm"},
        "neck": {"Neck", "Neck1", "Neck2"},
    }
    masks = {key: np.zeros(len(obj.data.vertices)) for key in allowed}
    memberships = {}
    for group in obj.vertex_groups:
        original = arm.data.bones.get(group.name) if arm else None
        membership = set()
        for region, carriers in allowed.items():
            bone = original
            while bone is not None:
                if bone.name in carriers:
                    membership.add(region)
                    break
                # Stop at unrelated body branches, even if their ancestor is Spine.
                if any(t in bone.name.lower() for t in
                       ("hair", "tail", "neck", "head", "hand", "foot")):
                    break
                if region != "arms" and "forearm" in bone.name.lower():
                    break
                if bone.name in {"LeftArm", "RightArm", "LeftLeg", "RightLeg", "Hips"}:
                    break
                bone = bone.parent
        memberships[group.index] = membership
    for vertex in obj.data.vertices:
        for group in vertex.groups:
            for region in memberships.get(group.group, ()):
                masks[region][vertex.index] += group.weight
    return {key: smoothstep(0.0, 0.45, value) for key, value in masks.items()}


# =========================================================================== body frames
class Mound:
    """A mass on the body wall: base point, outward normal, up/lateral axes, size."""

    def __init__(self, base, normal, lateral_hint, a, b, hmax, b_down=None):
        self.N = unit(np.asarray(normal, dtype=float))
        self.U = unit(UP - UP.dot(self.N) * self.N)
        lat = np.cross(self.U, self.N)
        self.L = lat if lat.dot(lateral_hint) >= 0 else -lat
        self.B = np.asarray(base, dtype=float)
        self.a, self.b, self.hmax = a, b, max(hmax, 0.02)
        self.b_down = b if b_down is None else b_down

    def coords(self, P):
        d = P - self.B
        return d @ self.N, d @ self.L, d @ self.U


def breast_mound(side, scale, lm=None):
    """Chest frame from native breast weights, or from torso geometry on simpler rigs."""
    pts, ws = [], []
    for obj in shaped_meshes():
        data = mesh_data(obj)
        w = data["w"][side]
        sel = w > 0.02
        pts.append(data["base"][sel])
        ws.append(w[sel])
    if not pts or sum(len(p) for p in pts) < 20:
        return geometric_breast_mound(side, scale, lm)
    pts, ws = np.concatenate(pts), np.concatenate(ws)
    rim = pts[(ws > 0.02) & (ws < 0.3)]
    core = pts[ws > 0.6] if (ws > 0.6).sum() > 10 else pts[ws > 0.3]
    c0 = rim.mean(axis=0)
    normal = np.linalg.svd(rim - c0, full_matrices=False)[2][2]
    if normal.dot([0, -1, 0]) < 0:  # characters face -Y in Blender
        normal = -normal
    normal = unit(normal + np.array([0, -0.6, 0]))
    centroid = core.mean(axis=0)
    base = centroid - (centroid - c0).dot(normal) * normal
    outward = np.array([1.0 if side == "L" else -1.0, 0, 0])
    m = Mound(base, normal, outward, 0.1, 0.1, 0.1)
    h, x, y = m.coords(pts[ws > 0.3])
    m.a = max(np.abs(x).max() * 1.15, 0.05 * scale)
    m.b = m.b_down = max(np.abs(y).max() * 1.3, 0.05 * scale)
    m.hmax = max(h.max(), 0.03 * scale)
    return m


def geometric_breast_mound(side, scale, lm=None):
    """Find a symmetric chest surface without relying on breast vertex groups.

    Bodies 01-03 are skinned to the torso only. Their spine landmarks still define the
    chest reliably; front-facing, body-weighted outfit vertices determine its depth. The
    same spatial frame then moves skin and clothing together.
    """
    lm = lm or landmarks()
    sx = 1.0 if side == "L" else -1.0
    spine1 = lm["spine1"]
    chest_z = spine1[2] - 0.018 * scale
    torso_y = (lm["spine"][1] + spine1[1]) * 0.5
    base = np.array([sx * 0.055 * scale, torso_y, chest_z])
    candidates = []
    for obj in shaped_meshes():
        if "_cloth_" not in obj.get("ap_part", ""):
            continue
        data = mesh_data(obj)
        P, N = data["base"], data["nrm"]
        body = body_fraction(obj)
        select = (
            (body > 0.5)
            & (sx * P[:, 0] > 0.012 * scale)
            & (sx * P[:, 0] < 0.15 * scale)
            & (np.abs(P[:, 2] - chest_z) < 0.085 * scale)
            & ((N @ np.array([0.0, -1.0, 0.0])) > 0.12)
        )
        if select.any():
            candidates.append(P[select])
    if not candidates:
        return None
    points = np.concatenate(candidates)
    depth = torso_y - points[:, 1]
    depth = depth[depth > 0.005 * scale]
    if len(depth) < 12:
        return None
    hmax = max(float(np.percentile(depth, 85)), 0.035 * scale)
    return Mound(
        base,
        [0.0, -1.0, 0.05],
        [sx, 0.0, 0.0],
        0.075 * scale,
        0.075 * scale,
        hmax,
        b_down=0.065 * scale,
    )


def landmarks():
    arm = skeleton()

    def g(name, fallback=None):
        v = bone_head(arm, name)
        return v if v is not None else fallback

    hips = g("Hips")
    lowback = g("LowerBack", hips + [0, 0, 0.07])
    spine = g("Spine", lowback + [0, 0, 0.1])
    upper_spine = g("Spine1", spine + [0, 0, 0.1])
    neck = g("Neck", upper_spine + [0, 0, 0.1])
    head = g("Head", neck + [0, 0, 0.08])
    upleg = g("LeftUpLeg", hips + [0.08, 0, 0])
    knee = g("LeftLeg", upleg - [0, 0, 0.42])
    ankle = g("LeftFoot", knee - [0, 0, 0.42])
    shoulder = g("LeftArm", spine + [0.12, 0, 0.18])
    elbow = g("LeftForeArm", shoulder + [0.2, 0, -0.1])
    wrist = g("LeftHand", elbow + [0.2, 0, -0.1])
    # Shape masks remain in original model space, independent of height/proportion preview.
    height = max(np.ptp(mesh_data(o)["base"][:, 2]) for o in shaped_meshes()) or 1.7
    return {
        "hips": hips,
        "lowback": lowback,
        "spine": spine,
        "upper_spine": upper_spine,
        "spine1": upper_spine,
        "neck": neck,
        "head": head,
        "upleg": upleg,
        "knee": knee,
        "ankle": ankle,
        "shoulder": shoulder,
        "elbow": elbow,
        "wrist": wrist,
        "k": height / 1.7,
    }


def body_frames():
    lm = landmarks()
    k = lm["k"]
    frames = {"lm": lm}
    for side in ("L", "R"):
        frames[f"chest_{side}"] = breast_mound(side, k, lm)
        sx = 1.0 if side == "L" else -1.0
        hips, upleg = lm["hips"], lm["upleg"]
        # Studio keeps the revision 2 butt frame: it only places the butt jiggle zone (Studio's
        # butt shape is expanded_butt), and existing zones are rebuilt from it on every save
        # (migrate_zones), so upstream 0.9.17's moved frame would change saved edits.
        base = np.array([sx * abs(upleg[0]) * 0.85, hips[1] + 0.01 * k, hips[2] - 0.09 * k])
        normal = np.array([sx * 0.25, 1.0, -0.15])  # backward, a bit outward and down
        frames[f"butt_{side}"] = Mound(
            base, normal, [sx, 0, 0], 0.11 * k, 0.13 * k, 0.12 * k, b_down=0.075 * k
        )
    belly_base = np.array([0, lm["lowback"][1], (lm["hips"][2] + lm["lowback"][2]) / 2 + 0.02 * k])
    frames["belly"] = Mound(belly_base, [0, -1, 0], [1, 0, 0], 0.11 * k, 0.10 * k, 0.10 * k)
    return frames


def model_capabilities(refresh=False):
    """Features the opened outfit can actually support; UI and export share this."""
    global _capabilities
    if _capabilities is not None and not refresh:
        return _capabilities
    arm = skeleton()
    names = [b.name for b in arm.data.bones] if arm else []

    def removable(keyword):
        if any(removable_bone(name, keyword) for name in names):
            return True
        return any(
            keyword in obj.get("ap_mesh_name", "").lower()
            or any(removable_bone(group.name, keyword) for group in obj.vertex_groups)
            for obj in shaped_meshes()
        )

    frames = body_frames() if arm and shaped_meshes() else {}
    _capabilities = {
        "chest_shape": all(frames.get(f"chest_{side}") is not None for side in ("L", "R")),
        "native_chest": any(name in names for name in ("LeftInnerBreast", "RightInnerBreast")),
        "skirt": removable("skirt"),
        "tail": removable("tail"),
    }
    _capabilities["clothes"] = _capabilities["skirt"] or _capabilities["tail"]
    return _capabilities


# =========================================================================== deformers
def footprint(P, m, scale=1.0):
    _, x, y = m.coords(P)
    b = np.where(y >= 0, m.b, m.b_down) * scale
    s2 = (x / (m.a * scale)) ** 2 + (y / b) ** 2
    return np.clip(1 - s2, 0, 1) ** 2


CHEST_MAX = 2.2  # chest Size's normal range (the 0.9.12 growth's); Larger sizes goes beyond


def _grow_0912(P, nrm, m, size, lift, depth, roundness, hs, soft, tip_h, h, y):
    """The 0.9.12 chest growth (unmasked) at one size."""
    grow = size - 1.0
    h_rel = np.clip(np.maximum(hs, 0) / max(tip_h or m.hmax, m.hmax), 0, 1.3)
    n_up, n_out, n_side = nrm @ m.U, nrm @ m.N, np.abs(nrm @ m.L)
    r = float(np.clip(roundness, -1.0, 1.0))
    base = 0.45 + 0.3 * r  # growth at the base against the tip's
    gain = base + (1 - base) * h_rel ** (2.0**-r)
    gain *= 1 - 0.8 * np.maximum(n_up, 0) + (0.3 + 0.4 * (soft - 0.5)) * np.maximum(-n_up, 0)
    gain *= 1 + 0.6 * (depth - 1) * np.maximum(n_out, 0) - 0.4 * (depth - 1) * n_side
    gain *= 1 + 0.25 * r * n_side  # round: full at the sides too
    amount = grow * m.hmax * 0.85 * gain
    d = amount[:, None] * nrm
    d += (grow * 0.25 * np.minimum(y, 0))[:, None] * m.U
    h_new = np.maximum(hs, 0) + amount * np.maximum(n_out, 0)
    droop = max(0.0, 0.36 * grow) + (soft - 0.5) * (0.4 * max(grow, 0.0) + 0.12) - 0.28 * lift
    tip = np.clip(h_new / (m.hmax * max(size, 0.5)), 0, 1.4)
    d -= (droop * h_new * tip)[:, None] * m.U
    return d


def grow_mound(
    P, nrm, m, mask, size, lift, depth=1.0, roundness=0.0, h_spot=None, soft=0.5, tip_h=None
):
    """Chest growth: the 0.9.12 growth up to its largest size (2.2): the breast inflates
    along its surface, the tip most and upward-facing surface least, the lower part fills
    and the outer part droops with size, so it hangs from the chest. Softness sets how
    heavily it droops and how full the lower part gets, Lift fights it. Depth projects it
    (or keeps it round and wide), Roundness goes from conical (growth at the tip) to full
    and round (growth over the whole breast). Beyond 2.2 (Larger sizes) the 2.2 shape grows
    as a whole (scaled about the base), so a very large breast keeps that round, hanging
    shape instead of stretching into a long, flat-fronted one. Below 1 it shrinks. `nrm`,
    `h_spot`: the direction and height shared by every layer at a spot, so the skin and the
    clothes on it grow alike; `tip_h`: that surface's tip height."""
    h, _, y = m.coords(P)
    mask = mask * smoothstep(-0.012, 0.012, h)
    soft = float(np.clip(soft, 0.0, 1.0))
    if not mask.any() or abs(size - 1) < 1e-6 and abs(lift) < 1e-6 and abs(soft - 0.5) < 1e-6:
        return np.zeros_like(P)
    hs = h if h_spot is None else h_spot
    core = min(size, CHEST_MAX)
    d = _grow_0912(P, nrm, m, core, lift, depth, roundness, hs, soft, tip_h, h, y) * mask[:, None]
    if size > CHEST_MAX:
        scale = ((size - 1.0) / (CHEST_MAX - 1.0)) ** 0.45
        d += (scale - 1.0) * (P + d - m.B[None, :]) * mask[:, None]
    return d


def grow_mound_r2(P, nrm, m, mask, size, lift, shape=1.0):
    """Chest growth: inflate along normals with gravity weighting and droop. Revision 2 (Studio 1.3, upstream 0.9.16), for legacy parts."""
    h, _, y = m.coords(P)
    mask = mask * smoothstep(-0.012, 0.012, h)
    if not mask.any() or abs(size - 1) < 1e-6 and abs(lift) < 1e-6:
        return np.zeros_like(P)
    grow = size - 1.0
    h_rel = np.clip(np.maximum(h, 0) / m.hmax, 0, 1.3)
    n_up, n_out, n_side = nrm @ m.U, nrm @ m.N, np.abs(nrm @ m.L)
    gain = 0.45 + 0.55 * h_rel
    gain *= 1 - 0.8 * np.maximum(n_up, 0) + 0.3 * np.maximum(-n_up, 0)
    gain *= 1 + 0.6 * (shape - 1) * np.maximum(n_out, 0) - 0.4 * (shape - 1) * n_side
    amount = grow * m.hmax * 0.85 * gain
    d = amount[:, None] * nrm
    d += (grow * 0.25 * np.minimum(y, 0))[:, None] * m.U
    h_new = np.maximum(h, 0) + amount * np.maximum(n_out, 0)
    droop = max(0.0, 0.36 * grow) - 0.28 * lift
    tip = np.clip(h_new / (m.hmax * max(size, 0.5)), 0, 1.4)
    d -= (droop * h_new * tip)[:, None] * m.U
    return d * mask[:, None]


def shape_mound(P, nrm, m, mask, s):
    """Fullness (upper against lower part, at about the same volume) and Spread (the
    breast turns about its base, so the tip points in or out)."""
    full, spread = s.get("chest_fullness", 0.0), s.get("chest_spread", 0.0)
    if abs(full) < 1e-6 and abs(spread) < 1e-6:
        return np.zeros_like(P)
    h, x, y = m.coords(P)
    scale = math.sqrt(max(s["chest_size"], 0.0))
    yy = y / np.where(y >= 0, m.b, m.b_down)
    mound = mask * smoothstep(0.0, 0.5 * m.hmax, h)
    upper, lower = smoothstep(-0.3, 0.7, yy), smoothstep(0.3, -0.7, yy)
    d = (full * 0.35 * m.hmax * scale * mound * (upper - lower))[:, None] * nrm
    d += (spread * 0.3 * scale * np.maximum(h, 0.0) * mask)[:, None] * m.L[None, :]
    return d


def move_mound(P, m, mask, spacing, height):
    """Shift a mound sideways/vertically with a wide soft falloff (no folds)."""
    if abs(spacing) < 1e-9 and abs(height) < 1e-9:
        return np.zeros_like(P)
    shift = spacing * m.L + height * m.U
    return mask[:, None] * shift[None, :]


def grow_balloon(P, m, center, mask, size, lift, upper=0.0):
    """Push everything in the mask outward from an interior center (skirts follow). The
    whole buttock fills. Upper (at any size) moves volume up into a full, high shelf with a
    flatter lower part, or down into a heavy, low butt; with size it also steers the
    growth."""
    h, _, y = m.coords(P)
    mask = mask * smoothstep(-0.01, 0.02, h)
    if not mask.any() or abs(size - 1) < 1e-6 and abs(lift) < 1e-6 and abs(upper) < 1e-6:
        return np.zeros_like(P)
    grow = size - 1.0
    r = P - center
    dist = np.linalg.norm(r, axis=1, keepdims=True) + 1e-9
    up = (r / dist) @ m.U
    above, below = np.maximum(up, 0), np.maximum(-up, 0)
    gain = 1 + 0.9 * upper * above - (0.2 + 0.5 * upper) * below
    d = r * (grow * 0.9 * np.maximum(gain, 0.2))[:, None]
    reach = np.clip(np.maximum(h, 0) / m.hmax, 0, 1.5)
    if abs(upper) > 1e-6:
        yy = y / np.where(y >= 0, m.b, m.b_down)
        shelf = smoothstep(-0.3, 0.5, yy) - 0.7 * smoothstep(0.1, -0.7, yy)
        amount = (
            upper * 0.32 * m.hmax * math.sqrt(max(size, 0.3)) * shelf * smoothstep(0.0, 0.4, reach)
        )
        d += (
            amount[:, None] * (r / dist)
            + (upper * 0.1 * m.hmax * smoothstep(0.0, 0.6, reach))[:, None] * m.U
        )
    droop = max(0.0, 0.1 * grow) - 0.2 * lift
    d -= (droop * m.hmax * reach * reach)[:, None] * m.U
    return d * mask[:, None]


def grow_thigh_back(P, nrm, m, size, k):
    """Under a grown butt the back of the upper thigh fills out with it (about a third of
    the butt's growth just below the buttock, fading out 12 cm lower), so the butt blends
    into the thigh instead of ending in a step."""
    grow = size - 1.0
    if abs(grow) < 1e-6:
        return np.zeros_like(P)
    h, x, y = m.coords(P)
    edge = -m.b_down  # the buttock's lower edge
    below = smoothstep(edge + 0.04 * k, edge - 0.01 * k, y) * (
        1 - smoothstep(edge - 0.04 * k, edge - 0.14 * k, y)
    )
    across = np.clip(1 - (x / (1.15 * m.a)) ** 2, 0, 1)
    back = smoothstep(0.0, 0.4, nrm @ m.N) * smoothstep(-0.04, 0.0, h)
    amount = grow * 0.3 * m.hmax * below * across * back
    return amount[:, None] * nrm


def belly_params(s, k):
    """Centre height, half width and sag of the belly bump (from the belly sliders)."""
    return {
        "yc": (-0.01 + 0.05 * s.get("belly_height", 0.0)) * k,
        "wx": 0.08 * k * s.get("belly_width", 1.0),
        "sag": s.get("belly_sag", 0.0),
    }


def belly_mask(P, m, k, bp=None):
    bp = bp or belly_params({}, k)
    h, x, y = m.coords(P)
    sag = bp["sag"]
    below = 0.085 * k * max(1 + 0.4 * sag, 0.6)
    above = 0.06 * k * max(1 - 0.3 * sag, 0.6)
    dy = y - bp["yc"]
    sy = np.where(dy >= 0, above, below)
    bump = np.exp(-0.5 * ((x / bp["wx"]) ** 2 + (dy / sy) ** 2))
    return bump * smoothstep(-0.05, 0.03, h)


def fold_line(m, s, k):
    """Height of the hip-line fold: the belly mass sits above it and hangs over it (Fold
    height moves it)."""
    return m.B[2] - 0.055 * k + 0.04 * k * s.get("belly_hipline", 0.0)


def belly_top(m, s, k):
    """Height where the belly meets the underbust (Height moves it only a little: it moves
    the belly's fullest part, not the fat up under the breasts)."""
    return m.B[2] + 0.11 * k + 0.015 * k * s.get("belly_height", 0.0)


def belly_lateral(P, m, s, k):
    """Across the belly: Gaussian, front layer only; a bigger belly is also wider."""
    bp = belly_params(s, k)
    h, x, _ = m.coords(P)
    sigma = 1.3 * bp["wx"] * (1 + 0.12 * max(s.get("belly", 1.0) - 1.0, 0.0))
    return np.exp(-0.5 * (x / sigma) ** 2) * smoothstep(-0.05, 0.03, h)


def belly_fold_z(P, m, s, k):
    """Height of the belly's lower edge per vertex: the hip-line fold, rising towards the
    hips (a U, as the groin lines run up to the hip bones)."""
    bp = belly_params(s, k)
    _, x, _ = m.coords(P)
    return fold_line(m, s, k) + 0.035 * k * np.minimum((x / (1.45 * bp["wx"])) ** 4, 2.0)


def belly_region(P, m, s, k):
    """Where the belly mass is, 0..1: between the hip-line fold and the underbust."""
    z0, top = belly_fold_z(P, m, s, k), belly_top(m, s, k)
    v = P[:, 2] - z0
    inside = smoothstep(-0.004 * k, 0.02 * k, v) * (
        1 - smoothstep(top - z0 - 0.04 * k, top - z0, v)
    )
    return belly_lateral(P, m, s, k) * inside


def _bezier(P0, P1, P2, P3, n):
    t = np.linspace(0.0, 1.0, n)[:, None]
    return (1 - t) ** 3 * P0 + 3 * (1 - t) ** 2 * t * P1 + 3 * (1 - t) * t**2 * P2 + t**3 * P3


def belly_profile(p, H, vtip, hang, crease=0.5, top=0.0, n=48):
    """Side profile of a grown belly, from the hip-line fold (0, 0) to the underbust (0, H),
    as (forward, up) points evenly spaced along it, and the fraction of the length where the
    front-most point (p, vtip) is. The apron's underside leaves the fold in a straight line
    at an angle to the body (Crease: high, it runs down almost flat against the body, a
    tight V; low, it opens wide), then rounds under the bottom, `hang` below the fold, and
    comes up to the front-most point. Above it the upper belly runs back to the underbust
    almost along the body (`top` > 0 fills it out), so the mass sits low, not under the
    breasts. With p = 0 it is the straight original line, so small sizes change little."""
    theta = math.radians(68.0 - 60.0 * float(np.clip(crease, 0.0, 1.0)))  # from straight down
    A, F, T = np.zeros(2), np.array([p, vtip]), np.array([0.0, H])
    t0 = np.array([math.sin(theta), -math.cos(theta)])
    # the straight underside reaches about 60% of the hang (never past half the reach)
    ell = min(0.6 * hang / max(math.cos(theta), 1e-3), 0.5 * p / max(math.sin(theta), 1e-3))
    S = A + t0 * ell
    line = A + np.linspace(0.0, 1.0, n // 3)[:, None] * (S - A)
    # round bottom: from the straight part down to the lowest point (level there), then up
    # to the front-most point; two round arcs, so a long apron stays round, not pointed
    L = np.array([S[0] + 0.4 * max(p - S[0], 0.0), -hang])
    a = 0.55 * float(np.linalg.norm(L - S))
    low = _bezier(S, S + t0 * a, L - np.array([a, 0.0]), L, n // 2)[1:]
    ax, ay = 0.55 * (p - L[0]), 0.55 * (vtip + hang)
    rise = _bezier(L, L + np.array([ax, 0.0]), F - np.array([0.0, ay]), F, n // 2)[1:]
    bottom = np.concatenate([low, rise])
    span = H - vtip
    # a belly reaching far forward against its height keeps a round front, not a wedge
    full = 0.32 * float(smoothstep(0.6, 1.5, p / max(span, 1e-6)))
    C1 = F + np.array([0.0, (0.42 + full + 0.15 * top) * span])
    C2 = T + np.array([(0.12 + 0.2 * max(top, 0.0)) * p, -0.45 * span])
    upper = _bezier(F, C1, C2, T, n)[1:]
    pts = np.concatenate([line, bottom, upper])
    t = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    t /= max(t[-1], 1e-9)
    return t, pts, float(t[len(line) + len(bottom) - 1])


def _profile_area(pts):
    """Side area between a profile and the original line (its volume per width)."""
    f, v = pts[:, 0], pts[:, 1]
    return 0.5 * abs(float(np.sum(f[:-1] * v[1:] - f[1:] * v[:-1])))


def belly_shape(s, k, H):
    """Front-most reach, its height and the apron's hang below the fold of a grown belly.
    Apron adds a flap of fat low down: it hangs further over the fold, the fullest point
    drops and the bottom reaches further forward (more volume), while the upper belly stays.
    Gravity at constant volume: Softness or Sag let the mass sit lower and hang further, and
    the reach adjusts so the side area (volume) stays that of the firm belly with the same
    apron."""
    grow = max(s["belly"] - 1.0, 0.0)
    sag = s.get("belly_sag", 0.0)
    soft = s.get("belly_soft", 0.4)
    apron = s.get("belly_apron", 0.3)
    crease = s.get("belly_crease", 0.5)
    p0 = 0.058 * k * grow * (1.0 + 0.45 * (apron - 0.3))
    if p0 <= 0:
        return 0.0, 0.4 * H, 0.0

    def hang(p, soft, sag):  # a very large belly also hangs lower (it can't go up)
        big = 1.0 + 0.7 * float(smoothstep(0.4, 1.2, p / H))
        base = (0.15 + 0.9 * apron) * (0.7 + 0.6 * soft) + 0.1 * sag
        return p * float(np.clip(base * big, 0.05, 1.8))

    lift = 0.035 * k * s.get("belly_height", 0.0)  # Height moves the fullest part

    def front(soft, sag):
        return float(
            np.clip(H * (0.38 - 0.1 * sag - 0.12 * soft - 0.12 * apron) + lift, 0.14 * H, 0.62 * H)
        )

    target = _profile_area(
        belly_profile(p0, H, front(0.0, 0.0), hang(p0, 0.0, 0.0), crease, -sag)[1]
    )
    vtip = front(soft, sag)
    p = p0
    for _ in range(4):  # the reach that keeps the volume
        area = _profile_area(belly_profile(p, H, vtip, hang(p, soft, sag), crease, -sag)[1])
        p *= target / max(area, 1e-12)
    return p, vtip, hang(p, soft, sag)


def _belly_map(P, m, s, k):
    """Where each vertex goes on a grown belly's side profile: forward and up offsets, the
    profile's outward direction there (forward, up parts), the weight across, the reach."""
    top = belly_top(m, s, k)
    z0 = belly_fold_z(P, m, s, k)
    H0 = top - fold_line(m, s, k)
    p, vtip, hang = belly_shape(s, k, H0)
    t, pts, t_front = belly_profile(
        p, H0, vtip, hang, s.get("belly_crease", 0.5), -s.get("belly_sag", 0.0)
    )
    tan = np.gradient(pts, axis=0)
    tan /= np.linalg.norm(tan, axis=1, keepdims=True) + 1e-12
    H = np.maximum(top - z0, 0.03 * k)  # shorter towards the hips (the fold rises)
    v = P[:, 2] - z0
    s_v = np.clip(v / H, 0.0, 1.0)
    # more skin grows below the navel than above it: the skin from the fold to the navel
    # makes the whole underside and apron, so the navel sits at the front. None of this at
    # small sizes, where nothing hangs.
    s_n = np.clip((m.B[2] + NAVEL * k - z0) / H, 0.15, 0.85)
    grown = min(p / (0.03 * k), 1.0)
    a = np.clip(s_n + (t_front - s_n) * grown, 0.05, 0.95)
    sv = np.where(s_v < s_n, s_v / s_n * a, a + (s_v - s_n) / (1 - s_n) * (1 - a))
    navel = s.get("belly_navel", 0.0)
    if navel and grown > 0:
        # Navel slides the skin round the navel up or down along the surface; the skin
        # further away stays where it was, so the belly keeps its shape
        x = m.coords(P)[1]
        local = np.exp(-0.5 * ((sv - a) / 0.18) ** 2) * np.exp(-0.5 * (x / (0.07 * k)) ** 2)
        sv = np.clip(sv + 0.2 * navel * grown * local, 0.0, 1.0)  # (stays in order)
    fwd = np.interp(sv, t, pts[:, 0])
    up = (np.interp(sv, t, pts[:, 1]) / H0) * H - v
    out_f, out_u = np.interp(sv, t, tan[:, 1]), -np.interp(sv, t, tan[:, 0])
    w = belly_lateral(P, m, s, k) * (v > 0) * (v < H)
    return fwd, up, out_f, out_u, w, p


def grow_belly(P, m, s, k):
    """Belly size. Growing: the front of the abdomen between the hip-line fold and the
    underbust takes a ball's side profile, round at the bottom and hanging over the fold
    (more with Softness, Sag or Apron), fullest a little below the middle. Shrinking: a
    flatter front."""
    grow = s["belly"] - 1.0
    if abs(grow) < 1e-6:
        return np.zeros_like(P)
    bp = belly_params(s, k)
    h, x, y = m.coords(P)
    sag = bp["sag"]
    if grow < 0:
        w = belly_mask(P, m, k, bp)
        lower = np.clip(-(y - bp["yc"]) / (0.07 * k), -1.0, 1.0)  # +1 below the centre
        d = (grow * 0.055 * k * w * (1 + 0.35 * sag * lower))[:, None] * m.N
        d += (grow * 0.25 * s.get("belly_width", 1.0) * w * x)[:, None] * m.L
        droop = 0.1 + 0.25 * max(sag, 0.0) - 0.15 * max(-sag, 0.0)
        d -= (grow * droop * w * np.maximum(h, 0))[:, None] * m.U
        return d
    fwd, up, _, _, w, p = _belly_map(P, m, s, k)
    d = (w * fwd)[:, None] * m.N + (w * up)[:, None] * m.U
    # the sides fill out where the front does (round outline from the front, not a box)
    spread = grow * 0.25 * s.get("belly_width", 1.0) * w * fwd / max(p, 1e-9)
    d += (spread * x)[:, None] * m.L
    return d


def grow_belly_r2(P, m, s, k):
    """A broad, smooth forward bump; height, width and sag from the belly sliders. Revision 2 (Studio 1.3, upstream 0.9.16), for legacy parts."""
    grow = s["belly"] - 1.0
    if abs(grow) < 1e-6:
        return np.zeros_like(P)
    bp = belly_params(s, k)
    h, x, y = m.coords(P)
    w = belly_mask(P, m, k, bp)
    sag = bp["sag"]
    lower = np.clip(-(y - bp["yc"]) / (0.07 * k), -1.0, 1.0)  # +1 below the centre
    d = (grow * 0.055 * k * w * (1 + 0.35 * sag * lower))[:, None] * m.N
    d += (grow * 0.25 * s.get("belly_width", 1.0) * w * x)[:, None] * m.L
    droop = 0.1 + 0.25 * max(sag, 0.0) - 0.15 * max(-sag, 0.0)
    d -= (grow * droop * w * np.maximum(h, 0))[:, None] * m.U
    return d


def belly_fold(P, m, s, k):
    """A soft crease under the belly with a small roll of flesh above it (not smoothed, so
    it stays crisp; deeper on a bigger belly)."""
    fold = s.get("belly_fold", 0.0)
    if fold <= 0:
        return np.zeros_like(P)
    bp = belly_params(s, k)
    h, x, y = m.coords(P)
    yf = bp["yc"] + (0.01 + 0.07 * s.get("belly_fold_height", 0.0)) * k  # 0 = navel
    lat = np.exp(-0.5 * (x / (0.11 * k * s.get("belly_width", 1.0))) ** 2)
    front = smoothstep(0.02 * k, 0.07 * k, h)
    amount = fold * (1.0 + min(max(s["belly"] - 1.0, 0.0), 1.0)) * lat * front  # (0.9.16 range)
    crease = np.exp(-0.5 * ((y - yf) / (0.012 * k)) ** 2)
    roll = np.exp(-0.5 * ((y - yf - 0.03 * k) / (0.02 * k)) ** 2)
    d = (-0.02 * k * amount * crease)[:, None] * m.N
    d += (0.016 * k * amount * roll)[:, None] * (0.8 * m.N - 0.5 * m.U)
    return d


def thigh_mask(P, a0, a1, radius, side_sign):
    axis = a1 - a0
    t = (P - a0) @ axis / axis.dot(axis)
    closest = a0 + np.clip(t, 0, 1)[:, None] * axis
    dist = np.linalg.norm(P - closest, axis=1)
    # soft tissue of the upper thigh: full near the top, fading out well above the knee
    w = smoothstep(-0.05, 0.12, t) * (1 - smoothstep(0.3, 0.7, t))
    w *= 1 - smoothstep(radius * 0.75, radius, dist)
    w *= smoothstep(0.0, 0.02, side_sign * P[:, 0])
    return w


def girth(P, a0, a1, factor, t_lo, t_hi, radius, side_sign=0.0):
    """Scale distance from the a0->a1 axis by factor, faded along the axis and by distance."""
    if abs(factor - 1) < 1e-6:
        return np.zeros_like(P)
    axis = a1 - a0
    t = (P - a0) @ axis / axis.dot(axis)
    closest = a0 + np.clip(t, 0, 1)[:, None] * axis
    r = P - closest
    dist = np.linalg.norm(r, axis=1)
    w = smoothstep(t_lo[0], t_lo[1], t) * (1 - smoothstep(t_hi[0], t_hi[1], t))
    w *= 1 - smoothstep(radius * 0.75, radius, dist)
    if side_sign:
        w *= smoothstep(0.0, 0.02, side_sign * P[:, 0])
    return r * (factor - 1) * w[:, None]


def butt_support(P, lm):
    """Anatomical vertical support: exactly zero below the gluteal fold.

    Hips is near the femoral heads, not the lower edge of the buttocks. The
    previous support extended 24 cm below it and accidentally grew the thigh.
    """
    z = (P[:, 2] - lm["hips"][2]) / lm["k"]
    return smoothstep(-0.13, -0.06, z) * (1 - smoothstep(0.09, 0.17, z))


def expanded_butt(P, s, lm):
    """All butt controls share a raised dome and a protected lower boundary.

    Size and lift use the same support as the added controls; retaining the old
    low balloon would keep its thigh bulge even with the new controls fixed.
    """
    active = any(abs(s.get(key, SLIDERS[key][1]) - SLIDERS[key][1]) > 1e-9
                 for key in ("butt_size", "butt_lift") + BUTT_SLIDERS)
    if not active:
        return np.zeros_like(P)
    k, hips = lm["k"], lm["hips"]
    x = (P[:, 0] - hips[0]) / k
    y = (P[:, 1] - hips[1]) / k
    z = (P[:, 2] - hips[2]) / k
    vertical = butt_support(P, lm)
    lateral = 1 - smoothstep(0.15, 0.24, np.abs(x))
    rear = smoothstep(0.005, 0.07, y)
    envelope = vertical * lateral * rear
    d = np.zeros_like(P)
    side = np.tanh(x / 0.04)
    for sign in (-1.0, 1.0):
        # A wide dome covers the outer quadrants instead of just the rear tip.
        rx = (x - sign * 0.072) / 0.103
        rz = (z + 0.008) / 0.105
        dome = np.exp(-0.75 * (rx * rx + rz * rz))
        mask = envelope * dome * smoothstep(-0.025, 0.035, sign * x)
        projection = s.get("butt_projection", 1.0) - 1.0
        width = s.get("butt_width", 1.0) - 1.0
        roundness = s.get("butt_roundness", 0.0)
        upper = np.exp(-0.5 * ((z - 0.055) / 0.046) ** 2)
        lower = np.exp(-0.5 * ((z + 0.065) / 0.037) ** 2)
        outer = smoothstep(0.055, 0.125, np.abs(x))
        size = s.get("butt_size", 1.0) - 1.0
        lift = s.get("butt_lift", 0.0)
        # Roundness fills both rear and outer arcs with a gentle upward component.
        rear_amount = (0.095 * size + 0.11 * projection + 0.046 * roundness
                       + 0.070 * s.get("butt_upper_fullness", 0.0) * upper
                       + 0.042 * s.get("butt_lower_fullness", 0.0) * lower
                       + 0.018 * s.get("butt_outer_fullness", 0.0) * outer
                       + 0.022 * lift * (upper - lower))
        # Upper (shape engine 3, upstream 0.9.17's control in Studio's butt): moves volume
        # into a full, high shelf or down into a heavy, low butt, at any size, and still
        # ends at the gluteal fold (butt_support).
        shelf = s.get("butt_upper", 0.0) * math.sqrt(max(s.get("butt_size", 1.0), 0.3))
        rear_amount = rear_amount + shelf * (0.060 * upper - 0.042 * lower)
        d[:, 1] += k * rear_amount * mask
        d[:, 0] += k * side * mask * (0.045 * size + 0.07 * width + 0.025 * roundness * outer
                                     + 0.035 * s.get("butt_outer_fullness", 0.0) * outer)
        d[:, 2] += k * mask * (roundness * 0.009 * (-rz) + 0.022 * lift + 0.012 * shelf * upper)
    return d


def butt_displacement(P, data, s, lm):
    mask = np.asarray(data.get("body_masks", {}).get("pelvis", 1.0))
    return expanded_butt(P, s, lm) * mask[..., None]


def leg_displacement(P, s, lm):
    """Independent thigh, calf and joint contours in each leg's rest frame."""
    if all(abs(s.get(key, SLIDERS[key][1]) - SLIDERS[key][1]) < 1e-9
           for key in LEG_SLIDERS):
        return np.zeros_like(P)
    k = lm["k"]
    d = np.zeros_like(P)
    for sign in (-1.0, 1.0):
        up = lm["upleg"] * [sign, 1, 1]
        knee = lm["knee"] * [sign, 1, 1]
        ankle = lm["ankle"] * [sign, 1, 1]
        axis = knee - up
        t = (P - up) @ axis / max(float(axis @ axis), 1e-10)
        radial = P - (up + np.clip(t, 0, 1)[:, None] * axis)
        radius = np.linalg.norm(radial, axis=1)
        side = smoothstep(-0.01 * k, 0.025 * k, sign * P[:, 0])
        thigh = smoothstep(0.07, 0.29, t) * (1 - smoothstep(0.72, 1.0, t))
        thigh *= (1 - smoothstep(0.16 * k, 0.23 * k, radius)) * side
        x, y = radial[:, 0], radial[:, 1]
        d[:, 0] += thigh * x * (s.get("thigh_width", 1.0) - 1.0)
        d[:, 1] += thigh * y * (s.get("thigh_depth", 1.0) - 1.0)
        d[:, 1] -= thigh * smoothstep(0.0, 0.055 * k, -y) * 0.045 * k * s.get("thigh_front_fullness", 0.0)
        d[:, 1] += thigh * smoothstep(0.0, 0.055 * k, y) * 0.045 * k * s.get("thigh_back_fullness", 0.0)
        d[:, 0] -= sign * thigh * smoothstep(0.0, 0.05 * k, -sign * x) * 0.035 * k * s.get("thigh_inner_fullness", 0.0)
        d[:, 0] += sign * thigh * smoothstep(0.0, 0.05 * k, sign * x) * 0.040 * k * s.get("thigh_outer_fullness", 0.0)

        shin = ankle - knee
        u = (P - knee) @ shin / max(float(shin @ shin), 1e-10)
        r = P - (knee + np.clip(u, 0, 1)[:, None] * shin)
        near = (1 - smoothstep(0.105 * k, 0.17 * k, np.linalg.norm(r, axis=1))) * side
        across_knee = smoothstep(-0.025 * k, 0.025 * k, P[:, 2] - knee[2])
        whole_radial = radial * across_knee[:, None] + r * (1 - across_knee[:, None])
        whole = smoothstep(0.04, 0.23, t) * (1 - smoothstep(0.87, 1.02, u)) * side
        whole *= 1 - smoothstep(0.16 * k, 0.23 * k, np.linalg.norm(whole_radial, axis=1))
        d += whole[:, None] * whole_radial * (s.get("leg_thickness", 1.0) - 1.0)
        calf = smoothstep(0.02, 0.20, u) * (1 - smoothstep(0.66, 0.94, u)) * near
        d[:, 0] += calf * r[:, 0] * (s.get("calf_size", 1.0) * s.get("calf_width", 1.0) - 1.0)
        d[:, 1] += calf * r[:, 1] * (s.get("calf_size", 1.0) * s.get("calf_depth", 1.0) - 1.0)
        knee_mask = (1 - smoothstep(0.025 * k, 0.08 * k, np.abs(P[:, 2] - knee[2]))) * near
        ankle_mask = (1 - smoothstep(0.02 * k, 0.065 * k, np.abs(P[:, 2] - ankle[2]))) * near
        ankle_mask *= smoothstep(-0.025 * k, 0.005 * k, P[:, 2] - ankle[2])
        for mask, factor, center in ((knee_mask, s.get("knee_size", 1.0), knee),
                                     (ankle_mask, s.get("ankle_size", 1.0), ankle)):
            d[:, :2] += mask[:, None] * (factor - 1.0) * (P[:, :2] - center[:2])
    return d


def arm_displacement(P, s, lm):
    """Radial limb scaling around the rest-pose bones, with soft joint fades."""
    if all(abs(s.get(key, 1.0) - 1.0) < 1e-9 for key in ARM_SLIDERS):
        return np.zeros_like(P)
    k = lm["k"]
    d = np.zeros_like(P)
    for sign in (-1.0, 1.0):
        shoulder = lm["shoulder"] * [sign, 1, 1]
        elbow = lm["elbow"] * [sign, 1, 1]
        wrist = lm["wrist"] * [sign, 1, 1]
        upper = elbow - shoulder
        lower = wrist - elbow
        t = (P - shoulder) @ upper / max(float(upper @ upper), 1e-10)
        u = (P - elbow) @ lower / max(float(lower @ lower), 1e-10)
        ru = P - (shoulder + np.clip(t, 0, 1)[:, None] * upper)
        rl = P - (elbow + np.clip(u, 0, 1)[:, None] * lower)
        side = smoothstep(0.02 * k, 0.07 * k, sign * P[:, 0])
        near_upper = (1 - smoothstep(0.09 * k, 0.145 * k, np.linalg.norm(ru, axis=1))) * side
        near_lower = (1 - smoothstep(0.08 * k, 0.13 * k, np.linalg.norm(rl, axis=1))) * side
        upper_band = smoothstep(0.0, 0.17, t) * (1 - smoothstep(0.82, 1.08, t)) * near_upper
        lower_band = smoothstep(-0.08, 0.15, u) * (1 - smoothstep(0.72, 1.0, u)) * near_lower
        d += upper_band[:, None] * ru * (s.get("upper_arm_thickness", 1.0) - 1.0)
        d += lower_band[:, None] * rl * (s.get("forearm_thickness", 1.0) - 1.0)
        across = smoothstep(-0.05, 0.05, t - 1.0)
        radial = ru * (1 - across[:, None]) + rl * across[:, None]
        whole = smoothstep(0.0, 0.17, t) * (1 - smoothstep(0.75, 1.0, u)) * side
        whole *= 1 - smoothstep(0.09 * k, 0.145 * k, np.linalg.norm(radial, axis=1))
        d += whole[:, None] * radial * (s.get("arm_thickness", 1.0) - 1.0)
    return d


def neck_displacement(P, data, s, lm):
    """Neck girth and width around the neck bone's axis (mesh only; the head and the
    shoulders keep their shape: only flesh and collar the game skins to the neck move)."""
    thick, width = s.get("neck_thickness", 1.0), s.get("neck_width", 1.0)
    if abs(thick - 1.0) < 1e-9 and abs(width - 1.0) < 1e-9:
        return np.zeros_like(P)
    k = lm["k"]
    a0, a1 = lm["neck"], lm["head"]
    axis = a1 - a0
    t = (P - a0) @ axis / max(float(axis @ axis), 1e-10)
    radial = P - (a0 + np.clip(t, 0, 1)[:, None] * axis)
    near = 1 - smoothstep(0.07 * k, 0.11 * k, np.linalg.norm(radial, axis=1))
    w = np.asarray(data.get("body_masks", {}).get("neck", 0.0)) * near
    w = w * smoothstep(-0.35, 0.1, t) * (1 - smoothstep(0.9, 1.3, t))
    d = np.zeros_like(P)
    d[:, 0] = w * radial[:, 0] * (thick * width - 1.0)
    d[:, 1] = w * radial[:, 1] * (thick - 1.0)
    return d


def fullness_segments(lm):
    """The skeleton axes Overall fullness grows around: the spine (hips to neck), each leg
    (hip, knee, ankle) and each arm (shoulder, elbow, wrist)."""
    segs = [(lm["hips"], lm["lowback"]), (lm["lowback"], lm["spine"]), (lm["spine"], lm["upper_spine"]),
            (lm["upper_spine"], lm["neck"])]
    for sign in (-1.0, 1.0):
        m = np.array([sign, 1.0, 1.0])
        segs += [(lm["hips"] * [0, 1, 1] + (lm["upleg"] - lm["hips"]) * m, lm["upleg"] * m),
                 (lm["upleg"] * m, lm["knee"] * m), (lm["knee"] * m, lm["ankle"] * m),
                 (lm["upper_spine"] * [0, 1, 1] + (lm["shoulder"] - lm["upper_spine"]) * m * [0.35, 1, 1], lm["shoulder"] * m),
                 (lm["shoulder"] * m, lm["elbow"] * m), (lm["elbow"] * m, lm["wrist"] * m)]
    return segs


def fullness_displacement(P, data, s, lm):
    """Overall fullness: the torso, arms and legs (and the clothes on them) move out or in by
    up to 1 cm at the ends of the slider. Head, hands, feet, hair and other parts that are not
    outfit meshes keep their shape.

    Batch D correction: the direction and amount are one spatial field around the skeleton
    axes (blended smoothly between neighbouring axes), the same for every mesh and layer.
    0.1.0-alpha.1 moved each vertex along its own mesh's normal with a mask from its own
    skinning weights, so skin, clothes, both faces of thin cloth and accessories lying on
    the body moved by different amounts in different directions and could cross (clipping
    reported by the user on Shalle 018/090 at 0.47)."""
    amount = s.get("body_fullness", 0.0)
    if abs(amount) < 1e-9 or "_cloth_" not in data.get("part", ""):
        return np.zeros_like(P)
    k = lm["k"]
    radial = np.zeros_like(P)
    total = np.zeros(len(P))
    best = np.full(len(P), np.inf)
    for a0, a1 in fullness_segments(lm):
        axis = a1 - a0
        t = np.clip((P - a0) @ axis / max(float(axis @ axis), 1e-12), 0.0, 1.0)
        r = P - (a0 + t[:, None] * axis)
        dist = np.linalg.norm(r, axis=1)
        best = np.minimum(best, dist)
        # soft nearest-axis blend: a vertex follows the axis it lies around, with a smooth
        # hand-over at the armpits, the crotch and the shoulders
        w = np.exp(-0.5 * (dist / (0.035 * k)) ** 2) + 1e-30
        radial += (w / np.maximum(dist, 1e-6))[:, None] * r
        total += w
    direction = radial / total[:, None]
    norm = np.linalg.norm(direction, axis=1)
    direction = direction / np.maximum(norm, 1e-6)[:, None]
    z = P[:, 2]
    # fade above the base of the neck, past the wrists and below the ankles (face, hands and
    # feet keep their shape); and off for anything far from every axis (loose accessories)
    neck = 1 - smoothstep(lm["neck"][2] - 0.02 * k, lm["neck"][2] + 0.03 * k, z)
    feet = smoothstep(lm["ankle"][2] - 0.01 * k, lm["ankle"][2] + 0.05 * k, z)
    wrist_x = abs(float(lm["wrist"][0]))
    hands = 1 - smoothstep(wrist_x - 0.04 * k, wrist_x + 0.01 * k, np.abs(P[:, 0]))
    near = 1 - smoothstep(0.20 * k, 0.28 * k, best)
    w = neck * feet * hands * near * np.minimum(norm * 4.0, 1.0)  # (no direction right on an axis)
    return (0.010 * k * amount * w)[:, None] * direction


def ribcage_displacement(P, s, lm):
    """Reshape the chest wall without scaling the breast mounds.

    Front depth uses a smooth saturation beyond the chest wall, so projected
    surface translates with that wall instead of being enlarged along with it.
    Width is also saturated outside the torso; limbs are excluded by carriers.
    """
    if all(abs(s.get(key, SLIDERS[key][1]) - SLIDERS[key][1]) < 1e-9
           for key in TORSO_SLIDERS):
        return np.zeros_like(P)
    k = lm["k"]
    low, top = lm["spine"][2] - 0.035 * k, lm["neck"][2] - 0.02 * k
    z = P[:, 2]
    span = max(top - low, 0.1 * k)
    t = np.clip((z - low) / span, 0, 1)
    cy = lm["spine"][1] * (1 - t) + lm["upper_spine"][1] * t
    x = P[:, 0]
    y = P[:, 1] - cy
    band = smoothstep(low - 0.055 * k, low + 0.055 * k, z)
    band *= 1 - smoothstep(top - 0.025 * k, top + 0.025 * k, z)
    band *= 1 - smoothstep(0.16 * k, 0.23 * k, np.abs(x))
    band *= 1 - smoothstep(0.22 * k, 0.3 * k, np.abs(y))
    upper = smoothstep(lm["upper_spine"][2] - 0.02 * k,
                       lm["upper_spine"][2] + 0.045 * k, z)
    d = np.zeros_like(P)
    lateral = 0.13 * k * np.tanh(x / (0.13 * k))
    d[:, 0] = band * lateral * (s.get("ribcage_width", 1.0) - 1.0
                               + (s.get("upper_chest_width", 1.0) - 1.0) * upper)
    # Cap the derivative at the front wall: breast protrusion is carried, not inflated.
    front = -0.064 * k * np.tanh(np.maximum(-y, 0) / (0.026 * k))
    back = 0.060 * k * np.tanh(np.maximum(y, 0) / (0.045 * k))
    d[:, 1] = band * (front + back) * (s.get("ribcage_depth", 1.0) - 1.0)
    d[:, 1] -= band * upper * smoothstep(0.0, 0.035 * k, -y) * 0.024 * k * s.get("upper_chest_fullness", 0.0)
    d[:, 1] += band * smoothstep(0.0, 0.04 * k, y) * 0.028 * k * s.get("upper_back_fullness", 0.0)
    return d


def chest_shared(meshes, frames):
    """Per breast, the growth mask shared by every layer at one spot (skin, bra cup, the
    cup's trim), and for pieces at an angle to the spot's surface (trims, frames, edges)
    also its growth direction and height. Each mesh has its own skin weights and normals,
    so per-vertex values grow the cup, its trim and the skin under it by different amounts
    in different directions: the trim cracks away from the cup, the skin pokes out between
    the cups and jewellery on the breast breaks up. Surfaces lying along the spot's surface
    keep their own direction (the breast keeps its round curvature), as do surfaces lying
    more than about 2 cm deeper (the underside of a breast). The shared direction is the
    outer surface's own (inner shells and the backs of trims face inward: averaged in, they
    would flatten the growth into a tube)."""
    key = tuple(mesh_identity(o) for o in meshes)
    if _shared_cache.get("key") == key:
        return _shared_cache["value"]
    out = {o.name: {} for o in meshes}
    for side in ("L", "R"):
        m = frames.get(f"chest_{side}")
        if m is None:
            continue
        f_mask, f_wide, f_nrm = _Field(m), _Field(m), _Field(m)
        top = np.full((f_mask.n, f_mask.n), -np.inf)  # outermost surface per spot
        own = {}
        for obj in meshes:
            data = mesh_data(obj)
            if "_cloth_" not in data["part"]:
                continue
            P = data["base"]
            front = m.coords(P)[0] > -0.012
            mask = np.maximum(smoothstep(0.0, 0.5, data["w"][side]), 0.8 * footprint(P, m))
            wide = np.maximum(smoothstep(0.0, 0.5, data["w"][side]), footprint(P, m, 1.6))
            own[obj.name] = (mask, wide, front)
            sel = front & (wide > 0.01)
            if sel.any():
                ones = np.ones(int(sel.sum()))
                np.maximum.at(top, f_mask._cells(P[sel]), m.coords(P[sel])[0])
                f_mask.add(P[sel], mask[sel], ones)
                f_wide.add(P[sel], wide[sel], ones)
        if f_mask.sum is None:
            continue
        f_mask.finish(1)
        f_wide.finish(1)
        pad = np.pad(top, 1, constant_values=-np.inf)
        n_ = f_mask.n
        top = np.max(
            [pad[1 + a : 1 + a + n_, 1 + b : 1 + b + n_] for a in (-1, 0, 1) for b in (-1, 0, 1)],
            axis=0,
        )
        inner = m.B - 0.5 * m.hmax * m.N  # inside the chest: outer surfaces face away from it
        for obj in meshes:
            if obj.name not in own:
                continue
            data = mesh_data(obj)
            P, nv = data["base"], data["nrm"]
            mask, wide, front = own[obj.name]
            outer = top[f_mask._cells(P)] - m.coords(P)[0] < 0.012
            facing = np.einsum("ij,ij->i", nv, P - inner) > 0
            sel = front & (wide > 0.01) & outer & facing
            if sel.any():
                f_nrm.add(P[sel], nv[sel], np.maximum(mask[sel], 0.05))
        if f_nrm.sum is None:
            continue
        f_nrm.finish(1)
        # the outermost layer's own tip height: growth is graded by height up to it (graded by
        # the skin's, a cup standing off the skin would grow evenly over its front: a tube)
        inside = (f_mask.grid > 0.5) & np.isfinite(top)
        tip = max(float(top[inside].max()) if inside.any() else m.hmax, m.hmax)
        for obj in meshes:
            if obj.name not in own:
                continue
            data = mesh_data(obj)
            P, n_own = data["base"], data["nrm"]
            mask, wide, front = own[obj.name]
            use = front & (f_mask.covered(P) > 0)
            n = f_nrm.at(P)
            n = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)
            h_own = m.coords(P)[0]
            h_top = top[f_mask._cells(P)]
            deep = h_top - h_own  # how far below the outermost surface
            alike = (1 - smoothstep(0.015, 0.03, deep)) * use
            # a surface lying along the spot's surface keeps its own direction (the breast's
            # own curvature keeps it round); trims, frames and edges at an angle to it take
            # the shared one
            alike *= 1 - smoothstep(0.55, 0.85, np.einsum("ij,ij->i", n, n_own))
            n = n_own + alike[:, None] * (n - n_own)
            n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
            with np.errstate(invalid="ignore"):  # (-inf where no outer layer: not used)
                h_spot = np.where(np.isfinite(h_top), h_own + alike * (h_top - h_own), h_own)
            out[obj.name][side] = (
                np.where(use, f_mask.at(P), mask),
                np.where(use, f_wide.at(P), wide),
                n,
                h_spot,
                tip,
            )
    _shared_cache["key"], _shared_cache["value"] = key, out
    return out


def displacement(P, data, s, frames, legacy=frozenset(), split=False, regions=False):
    """Every shape slider's change. Shape engine 3 leaves the belly out (recompute smooths
    that one less); a part in `legacy` keeps its revision 2 shape (see legacy_parts). With
    `split`, returns (everything else, the legacy parts' revision 2 contribution), so the
    shape engine 3 passes never touch a part that is still kept from before 1.4. With
    `regions` as well, returns (chest growth, region sliders, kept): the region sliders
    (hips, waist, thighs, butt, legs, arms, ribcage) are Studio's own smooth spatial fields
    and stay out of the soft-tissue passes, as in 1.3 (Batch D: averaging them on the layer
    grid and carrying accessories on them made the hips, pelvis and belly blocky)."""
    lm, k = frames["lm"], frames["lm"]["k"]
    N = data["nrm"]
    d = np.zeros_like(P)
    kept = np.zeros_like(P) if split else d  # without split: one field, exactly as 1.3
    growth = d
    if split and regions:
        growth = np.zeros_like(P)  # the chest growth only; d then holds the region sliders
    for side, sx in (("L", 1.0), ("R", -1.0)):
        chest = frames[f"chest_{side}"]
        if chest is not None and "_cloth_" in data["part"]:
            h = chest.coords(P)[0]
            if "chest" in legacy:  # revision 2 (Studio 1.3, upstream 0.9.16)
                mask = np.maximum(smoothstep(0.0, 0.5, data["w"][side]), 0.8 * footprint(P, chest))
                kept += grow_mound_r2(
                    P, N, chest, mask, s["chest_size"], s["chest_lift"], s["chest_shape"]
                )
                wide = np.maximum(smoothstep(0.0, 0.5, data["w"][side]), footprint(P, chest, 1.6))
                wide *= smoothstep(-0.03, 0.02, h)
                kept += move_mound(
                    P, chest, wide, s["chest_spacing"] * 0.025 * k, s["chest_height"] * 0.03 * k
                )
            else:
                shared = data.get("chest_shared", {}).get(side)
                if shared is not None:  # shared by the layers at each spot (chest_shared)
                    mask, wide, nrm, h_spot, tip = shared
                else:
                    mask = np.maximum(
                        smoothstep(0.0, 0.5, data["w"][side]), 0.8 * footprint(P, chest)
                    )
                    wide = np.maximum(
                        smoothstep(0.0, 0.5, data["w"][side]), footprint(P, chest, 1.6)
                    )
                    nrm, h_spot, tip = N, None, chest.hmax
                growth += grow_mound(
                    P,
                    nrm,
                    chest,
                    mask,
                    s["chest_size"],
                    s["chest_lift"],
                    s["chest_shape"],
                    s.get("chest_round", 0.0),
                    h_spot,
                    s.get("chest_soft", 0.5),
                    tip,
                )
                growth += shape_mound(P, nrm, chest, mask, s)
                wide = wide * smoothstep(-0.03, 0.02, h)
                growth += move_mound(
                    P, chest, wide, s["chest_spacing"] * 0.025 * k, s["chest_height"] * 0.03 * k
                )
        # Studio keeps its own butt (butt_displacement, stopping at the gluteal fold) and its
        # thigh girth; upstream 0.9.17's balloon, thigh-back fill and thigh/butt split are
        # not used (see UPSTREAM_INTEGRATION.md).
        up, kn = lm["upleg"] * [sx, 1, 1], lm["knee"] * [sx, 1, 1]
        d += girth(P, up, kn, s["thighs"], (-0.05, 0.12), (0.75, 1.0), 0.16 * k, sx)
    hips = lm["hips"]
    if abs(s["hips"] - 1) > 1e-6:
        band = smoothstep(hips[2] - 0.2 * k, hips[2] - 0.1 * k, P[:, 2]) * (
            1 - smoothstep(hips[2] + 0.02 * k, hips[2] + 0.1 * k, P[:, 2])
        )
        band *= 1 - smoothstep(0.2 * k, 0.26 * k, np.abs(P[:, 0]))
        d[:, 0] += P[:, 0] * (s["hips"] - 1) * band
    waist_c = (lm["lowback"] + lm["spine"]) / 2
    top, bottom = waist_c + [0, 0, 0.12 * k], waist_c - [0, 0, 0.1 * k]
    d += girth(P, bottom, top, s["waist"], (0.0, 0.35), (0.65, 1.0), 0.22 * k)
    if "belly" in legacy:
        kept += grow_belly_r2(P, frames["belly"], s, k)
    masks = data.get("body_masks", {})
    d += butt_displacement(P, data, s, lm)
    d += leg_displacement(P, s, lm) * np.asarray(masks.get("legs", 1.0))[..., None]
    d += arm_displacement(P, s, lm) * np.asarray(masks.get("arms", 1.0))[..., None]
    d += neck_displacement(P, data, s, lm)
    # (Overall fullness is added in recompute after the per-mesh smoothing: Codex review)
    ribs = ribcage_displacement(P, s, lm)
    for side in ("L", "R"):
        chest = frames[f"chest_{side}"]
        if chest is not None and ribs.any():
            # Carry each breast core with its attachment on the reshaped chest
            # wall. Its projected surface is not scaled into a larger breast.
            core = smoothstep(0.15, 0.65, data["w"][side])
            anchor = ribcage_displacement(chest.B[None, :], s, lm)[0]
            ribs += core[:, None] * (anchor - ribs)
    d += ribs * np.asarray(masks.get("torso", 1.0))[..., None]
    if split and regions:
        return growth, d, kept
    return (d, kept) if split else d


def smooth_field(disp, data, iterations=6, lam=0.5):
    """Laplacian-smooth a displacement field over the mesh, treating seam twins as one."""
    group, gedges, n = data["group"], data["gedges"], data["ngroups"]
    if not len(gedges) or not np.any(disp):
        return disp
    cnt = np.bincount(group, minlength=n).astype(float)
    g = np.stack([np.bincount(group, disp[:, i], minlength=n) for i in range(3)], axis=1)
    g /= np.maximum(cnt, 1)[:, None]
    a, b = gedges[:, 0], gedges[:, 1]
    deg = np.bincount(a, minlength=n) + np.bincount(b, minlength=n)
    has = deg > 0
    for _ in range(iterations):
        acc = np.stack(
            [
                np.bincount(a, g[b, i], minlength=n) + np.bincount(b, g[a, i], minlength=n)
                for i in range(3)
            ],
            axis=1,
        )
        avg = np.where(has[:, None], acc / np.maximum(deg, 1)[:, None], g)
        g = g + lam * (avg - g)
    return g[group]


def keep_midline(P, d, squeeze=True):
    """Nothing may cross the body's centre plane (keeps the cleavage from folding). Flesh
    pressed towards it is squeezed into a thin layer that rounds into the cleavage, not a
    flat wall. squeeze=False only stops actual crossing (after the layers were evened out,
    so they aren't squeezed differently)."""
    x0 = P[:, 0]
    ax0 = np.abs(x0)
    side = np.sign(x0)
    t = np.where(ax0 > 0.002, (x0 + d[:, 0]) * side, np.inf)  # distance on its own side
    if not squeeze:
        cross = t < 0.1 * ax0
        d[cross, 0] = (side * 0.1 * ax0 - x0)[cross]
        return d
    xc = np.minimum(ax0, 0.01)
    squeeze = t < xc
    if squeeze.any():
        new = xc[squeeze] * np.exp(np.minimum(t[squeeze] / np.maximum(xc[squeeze], 1e-9) - 1, 0))
        d[squeeze, 0] = side[squeeze] * new - x0[squeeze]
    return d


def skirt_deltas(arm, length):
    """Rest-position change of every skirt bone when each skirt chain is scaled from its
    first bone (the same change the mod builder makes to the game's skirt bones)."""
    out = {}
    if abs(length - 1.0) < 1e-6 or arm is None:
        return out
    mw = model_matrix(arm)
    for b in arm.data.bones:
        if "skirt" not in b.name.lower():
            continue
        root = b
        while root.parent is not None and "skirt" in root.parent.name.lower():
            root = root.parent
        if root is not b:
            out[b.name] = (length - 1.0) * (
                np.array(mw @ b.head_local) - np.array(mw @ root.head_local)
            )
    return out


def keep_midline_r2(P, d):
    """Nothing may cross the body's centre plane (keeps the cleavage from folding). Revision 2 (Studio 1.3, upstream 0.9.16), for legacy parts."""
    x0 = P[:, 0]
    x1 = x0 + d[:, 0]
    crossing = (np.abs(x0) > 0.002) & ((x1 * x0 < 0) | (np.abs(x1) < 0.2 * np.abs(x0)))
    d[crossing, 0] = 0.2 * x0[crossing] - x0[crossing]
    return d


def skirt_displacement(obj, deltas):
    """Vertices follow their skirt bones' rest change by their original skin weights."""
    names, idx, wts = weight_backup(obj)
    table = np.zeros((len(names), 3))
    for j, name in enumerate(names):
        if name in deltas:
            table[j] = deltas[name]
    return np.einsum("nk,nkc->nc", wts, table[idx])


# =========================================================================== soft tissue
# After the shape sliders:
# - heavy breasts hang slightly apart; the strip between them follows them
# - resting: flesh that sinks into the ribs (breasts) or the hips and thighs (belly) rests
#   on them instead; only new contact counts, so the original shape is kept exactly
# - layers: skin, clothes and accessories lying on each other move as one
# - accessories (belts, ropes, bags) ride on the surface they lie on
NAVEL = 0.03  # navel height above the belly frame's base, times the body scale
LAYER_RADIUS = 0.012  # m: surfaces this close in the original pose move as one
_phys: dict = {}
_shared_cache: dict = {}
_grid_cache: dict = {}


def _mesh_triangles(obj):
    me = obj.data
    me.calc_loop_triangles()
    t = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", t)
    return t.reshape(-1, 3)


class _HeightMap:
    """The outermost surface of some points along a frame's normal: what flesh rests on."""

    def __init__(self, m, pts, cell=0.006, span=(-0.4, 0.4, -0.7, 0.4)):
        self.m, self.cell = m, cell
        self.x0, x1, self.y0, y1 = span
        self.nx, self.ny = int((x1 - self.x0) / cell), int((y1 - self.y0) / cell)
        grid = np.full((self.nx, self.ny), -np.inf)
        h, x, y = m.coords(pts)
        ix, iy = ((x - self.x0) / cell).astype(int), ((y - self.y0) / cell).astype(int)
        ok = (ix >= 0) & (ix < self.nx) & (iy >= 0) & (iy < self.ny)
        np.maximum.at(grid, (ix[ok], iy[ok]), h[ok])
        for _ in range(2):  # vertices are 1-2 cm apart: the front-most within ~1.2 cm
            pad = np.pad(grid, 1, constant_values=-np.inf)
            grid = np.max(
                [
                    pad[1 + a : 1 + a + self.nx, 1 + b : 1 + b + self.ny]
                    for a in (-1, 0, 1)
                    for b in (-1, 0, 1)
                ],
                axis=0,
            )
        self.grid = grid

    def depth(self, X):
        """How far points are behind the surface (positive: inside the body)."""
        h, x, y = self.m.coords(X)
        ix, iy = ((x - self.x0) / self.cell).astype(int), ((y - self.y0) / self.cell).astype(int)
        ok = (ix >= 0) & (ix < self.nx) & (iy >= 0) & (iy < self.ny)
        S = np.where(
            ok, self.grid[np.clip(ix, 0, self.nx - 1), np.clip(iy, 0, self.ny - 1)], -np.inf
        )
        return np.where(np.isfinite(S), S - h, -np.inf)


def _arm_share(obj):
    names, idx, wts = weight_backup(obj)
    arm = np.array([any(k in n for k in ("Arm", "Hand", "Sleeve")) for n in names])
    return (wts * arm[idx]).sum(axis=1)


def _islands(data):
    """Connected piece of the mesh each vertex belongs to (seam twins joined)."""
    group, gedges, n = data["group"], data["gedges"], data["ngroups"]
    label = np.arange(n)
    if len(gedges):
        a, b = gedges[:, 0], gedges[:, 1]
        while True:
            low = np.minimum(label[a], label[b])
            new = label.copy()
            np.minimum.at(new, a, low)
            np.minimum.at(new, b, low)
            new = new[new]  # jump to the representative's label
            if np.array_equal(new, label):
                break
            label = new
    return label[group]


def _belt_like(P, data, z0, k):
    """Small separate pieces lying across the hip line in front, as a band (belts, buckles):
    not belly flesh (the belly rests on them) and not averaged with the layers under them
    (they ride on the surface, see _carry)."""
    isl = _islands(data)
    out = np.zeros(len(P), dtype=bool)
    ids, counts = np.unique(isl, return_counts=True)
    for i, cnt in zip(ids, counts, strict=True):
        if cnt > 0.08 * len(P):  # the body itself, not an accessory
            continue
        sel = isl == i
        z = P[sel, 2]
        if not (z.min() < z0 + 0.03 * k and z.max() > z0 - 0.04 * k and (P[sel, 1] < 0).any()):
            continue
        X = P[sel] - P[sel].mean(axis=0)
        small = np.ptp(P[sel], axis=0).max() < 0.08 * k  # a buckle, a loop
        axis = np.linalg.eigh(X.T @ X)[1][:, -1]  # the piece's long direction
        if small or abs(axis[2]) < 0.5:  # a band round the hips, not a strip down the body
            out |= sel
    return out


def _shared_weights(m, meshes, regions):
    """Region weights shared by every layer at one spot (skin, bra, straps): the meshes
    have their own skin weights, so per-vertex weights would move the bra and the skin
    under it by different amounts and the skin would show through."""
    field = _Field(m)
    for obj in meshes:
        w = regions[obj.name]
        sel = w > 0.01
        if sel.any():
            field.add(mesh_data(obj)["base"][sel], w[sel], np.ones(int(sel.sum())))
    if field.sum is None:
        return regions
    field.finish(1)
    out = {}
    for obj in meshes:
        w = regions[obj.name]
        out[obj.name] = field.at(mesh_data(obj)["base"]) * np.minimum(w / 0.05, 1.0)
    return out


def _physics_setup(frames, meshes):
    """What never changes for this character: triangles, vertex areas, the breast regions,
    the surfaces flesh rests on, where the outfit's cups are and what accessories lie on."""
    key = tuple(mesh_identity(o) for o in meshes)
    if _phys.get("key") == key and _phys.get("complete"):
        return _phys
    _phys.clear()  # (marked complete only at the end: an interrupted setup is rebuilt)
    _phys["key"] = key
    k = frames["lm"]["k"]
    per = {}
    for obj in meshes:
        P = mesh_data(obj)["base"]
        tris = _mesh_triangles(obj)
        cross = np.cross(P[tris[:, 1]] - P[tris[:, 0]], P[tris[:, 2]] - P[tris[:, 0]])
        area = np.zeros(len(P))
        for c in range(3):
            np.add.at(area, tris[:, c], np.linalg.norm(cross, axis=1) / 6.0)
        per[obj.name] = {
            "tris": tris,
            "area": area,
            "arm": _arm_share(obj),
            "bf": body_fraction(obj),
        }
    _phys["mesh"] = per
    # the breasts: region per side (the shaping's own mask), surface without both breasts
    chest = {}
    for side, sx in (("L", 1.0), ("R", -1.0)):
        m = frames[f"chest_{side}"]
        if m is None:
            continue
        regions = {}
        for obj in meshes:
            data = mesh_data(obj)
            P = data["base"]
            h = m.coords(P)[0]
            w = np.maximum(smoothstep(0.0, 0.5, data["w"][side]), 0.8 * footprint(P, m))
            w = w * smoothstep(-0.012, 0.012, h) * (1 - smoothstep(0.3, 0.6, per[obj.name]["arm"]))
            w = w * smoothstep(-0.005, 0.01, sx * P[:, 0])
            if "_cloth_" not in data["part"]:
                w = w * 0.0
            regions[obj.name] = w
        chest[side] = {"m": m, "w": _shared_weights(m, meshes, regions)}
    pts = []
    for obj in meshes:
        P = mesh_data(obj)["base"]
        keep = (per[obj.name]["bf"] > 0.5) & (per[obj.name]["arm"] < 0.4)
        for side in chest:
            keep &= footprint(P, chest[side]["m"], 1.25) <= 0  # whole columns under the breasts
        pts.append(P[keep])
    body_no_breasts = np.concatenate(pts)
    for side in chest:
        c = chest[side]
        c["surface"] = _HeightMap(c["m"], body_no_breasts)
        c["depth0"] = {o.name: c["surface"].depth(mesh_data(o)["base"]) for o in meshes}
    _phys["chest"] = chest
    # the belly rests on the hips, pubis and thighs: the body without the belly region
    mb = frames["belly"]
    wide = {"yc": 0.0, "wx": 0.13 * k, "sag": 1.0}
    pts = []
    for obj in meshes:
        P = mesh_data(obj)["base"]
        keep = (per[obj.name]["bf"] > 0.5) & (per[obj.name]["arm"] < 0.4)
        above = P[:, 2] > fold_line(mb, {}, k)  # the belly mass; below it: what it rests on
        keep &= ~((belly_mask(P, mb, k, wide) > 0.03) & above)
        for side in chest:
            keep &= footprint(P, chest[side]["m"], 1.25) <= 0
        pts.append(P[keep])
    belts = {}
    extra = []
    for obj in meshes:
        data = mesh_data(obj)
        belts[obj.name] = _belt_like(data["base"], data, fold_line(mb, {}, k), k)
        extra.append(data["base"][belts[obj.name]])  # the belly rests on them too
    surf = _HeightMap(mb, np.concatenate(pts + extra))
    _phys["belly"] = {
        "belts": belts,
        "surface": surf,
        "depth0": {o.name: surf.depth(mesh_data(o)["base"]) for o in meshes},
    }
    _phys["links"] = _accessory_links(frames, meshes, per)
    _phys["complete"] = True
    return _phys


def _accessory_links(frames, meshes, per):
    """For keeping accessories on the shaped body: the small separate pieces of the outfit
    below the chest (belts, buckles, ropes, bags, bows, frills), each vertex tied to the
    body or garment surface under it in the original pose: its 4 nearest vertices there
    (within 5 cm), their weights, the surface's direction there and the vertex's offset
    from it."""
    from mathutils.kdtree import KDTree

    lm = frames["lm"]
    lows = [
        frames[f"chest_{s}"].B[2] - frames[f"chest_{s}"].b_down
        for s in "LR"
        if frames.get(f"chest_{s}") is not None
    ]
    top = min(lows) if lows else lm["spine1"][2]
    names, b_mesh, b_vert, acc = [], [], [], {}
    for obj in meshes:
        data = mesh_data(obj)
        if "_cloth_" not in data["part"]:
            continue
        P = data["base"]
        isl = _islands(data)
        _, inv, cnt = np.unique(isl, return_inverse=True, return_counts=True)
        small = (cnt <= 0.08 * len(P))[inv.ravel()]  # not the body itself (as for belts)
        zone = (P[:, 2] > lm["knee"][2]) & (P[:, 2] < top) & (per[obj.name]["arm"] < 0.4)
        body = zone & ~small & (per[obj.name]["bf"] > 0.5)
        names.append(obj.name)
        b_mesh.append(np.full(int(body.sum()), len(names) - 1))
        b_vert.append(np.nonzero(body)[0])
        acc[obj.name] = np.nonzero(zone & small)[0]
    if not names or not sum(len(v) for v in b_vert):
        return None
    b_mesh, b_vert = np.concatenate(b_mesh), np.concatenate(b_vert)
    Pb = np.zeros((len(b_vert), 3))
    Nb = np.zeros((len(b_vert), 3))
    for i, name in enumerate(names):
        sel = b_mesh == i
        obj = bpy.data.objects[name]
        data = mesh_data(obj)
        Pb[sel] = data["base"][b_vert[sel]]
        Nb[sel] = _normals(obj, data["base"], data)[b_vert[sel]]  # as computed when shaped
    tree = KDTree(len(Pb))
    for i, co in enumerate(Pb):
        tree.insert(co, i)
    tree.balance()
    links = {}
    for name, ai in acc.items():
        if not len(ai):
            continue
        P = mesh_data(bpy.data.objects[name])["base"]
        idx = np.zeros((len(ai), 4), dtype=np.int64)
        dist = np.full((len(ai), 4), np.inf)
        for j, a in enumerate(ai):
            for c, (_, i, dd) in enumerate(tree.find_n(P[a], 4)):
                idx[j, c], dist[j, c] = i, dd
        near = dist[:, 0] < 0.05
        ai, idx, dist = ai[near], idx[near], dist[near]
        if not len(ai):
            continue
        w = 1.0 / np.maximum(dist, 0.002)
        w = np.where(np.isfinite(dist), w, 0.0)
        w /= w.sum(axis=1, keepdims=True)
        anchor = np.einsum("nc,ncx->nx", w, Pb[idx])
        n0 = np.einsum("nc,ncx->nx", w, Nb[idx])
        n0 /= np.linalg.norm(n0, axis=1, keepdims=True) + 1e-12
        reach = 1 - smoothstep(0.03, 0.05, dist[:, 0])  # far from the body: less carried
        links[name] = (ai, idx, w, P[ai] - anchor, n0, reach)
    return {"names": names, "mesh": b_mesh, "vert": b_vert, "Pb": Pb, "acc": links}


def _rotate(v, a, b):
    """Rotate vectors v by the rotations that take unit vectors a onto unit vectors b."""
    c = np.einsum("ij,ij->i", a, b)
    axis = np.cross(a, b)
    s = np.linalg.norm(axis, axis=1)
    k = axis / np.maximum(s, 1e-12)[:, None]
    kv = np.einsum("ij,ij->i", k, v)
    return v * c[:, None] + np.cross(k, v) * s[:, None] + k * (kv * (1 - c))[:, None]


def _carry(items):
    """Accessories ride on the shaped body: each vertex moves with the surface it lay on
    (its 4 nearest body vertices) and keeps its offset from it, turned with the surface. So
    a belt, rope or bag follows the belly and hips and is never swallowed by them; a belt
    under a hanging belly goes with the skin into the fold beneath it."""
    links = _phys.get("links")
    if not links or not links["acc"]:
        return
    byname = {obj.name: (obj, data, P, Q) for obj, data, P, Q in items}
    names, b_mesh, b_vert = links["names"], links["mesh"], links["vert"]
    Qb, Nb = links["Pb"].copy(), np.zeros_like(links["Pb"])
    for i, name in enumerate(names):
        sel = b_mesh == i
        if not sel.any() or name not in byname:
            continue
        obj, data, P, Q = byname[name]
        Qb[sel] = Q[b_vert[sel]]
    moved = np.linalg.norm(Qb - links["Pb"], axis=1) > 5e-4
    if not moved.any():
        return
    for i, name in enumerate(names):
        sel = b_mesh == i
        if sel.any() and moved[sel].any():
            obj, data, P, Q = byname[name]
            Nb[sel] = _normals(obj, Q, data)[b_vert[sel]]
    for name, (ai, idx, w, offset, n0, reach) in links["acc"].items():
        if name not in byname:
            continue
        obj, data, P, Q = byname[name]
        use = moved[idx].any(axis=1)
        if not use.any():
            continue
        a, ix, ww = ai[use], idx[use], w[use]
        anchor = np.einsum("nc,ncx->nx", ww, Qb[ix])
        n1 = np.einsum(
            "nc,ncx->nx", ww, np.where(moved[ix][:, :, None], Nb[ix], n0[use][:, None, :])
        )
        n1 /= np.linalg.norm(n1, axis=1, keepdims=True) + 1e-12
        target = anchor + _rotate(offset[use], n0[use], n1)
        Q[a] += reach[use][:, None] * (target - Q[a])


def _normals(obj, X, data):
    """Vertex normals of a shape (seam twins averaged, lightly smoothed)."""
    tris = _phys["mesh"][obj.name]["tris"]
    face = np.cross(X[tris[:, 1]] - X[tris[:, 0]], X[tris[:, 2]] - X[tris[:, 0]])
    n = np.zeros_like(X)
    for c in range(3):
        np.add.at(n, tris[:, c], face)
    n = smooth_field(n, data, iterations=3, lam=0.5)
    return n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)


def _rest_on(items, surface, depth0, weights, margin=0.002, most=0.035):
    """Flesh that sank into the surface below it rests on it (pushed back out along the
    frame's normal; only contact the original shape did not have, at most `most`)."""
    for obj, _data, _P, Q in items:
        w = weights[obj.name]
        sel = w > 0.1
        if not sel.any():
            continue
        extra = surface.depth(Q) + margin - np.maximum(depth0[obj.name] + margin, 0.0)
        push = np.where(sel & np.isfinite(extra) & (extra > 0) & (extra < most), extra, 0.0)
        Q += (push * w)[:, None] * surface.m.N[None, :]


class _Field:
    """One value per spot of a mass, shared by every layer there: values of all vertices
    are averaged into cells across the mass (frame x, y of the original shape) and blurred,
    then read back. So skin and the clothes on it always move together (no gaps). Values
    are numbers or vectors."""

    def __init__(self, m, cell=0.008, span=0.3):
        self.m, self.cell, self.span = m, cell, span
        self.n = int(2 * span / cell)
        self.sum = None
        self.cnt = np.zeros((self.n, self.n))

    def _cells(self, P):
        _, x, y = self.m.coords(P)
        ix = np.clip(((x + self.span) / self.cell).astype(int), 0, self.n - 1)
        iy = np.clip(((y + self.span) / self.cell).astype(int), 0, self.n - 1)
        return ix, iy

    def add(self, P, values, weight):
        ix, iy = self._cells(P)
        if self.sum is None:
            self.sum = np.zeros((self.n, self.n) + values.shape[1:])
        np.add.at(self.sum, (ix, iy), values * weight.reshape((-1,) + (1,) * (values.ndim - 1)))
        np.add.at(self.cnt, (ix, iy), weight)

    def finish(self, blur):
        n = self.n
        s = self.sum if self.sum is not None else np.zeros((n, n))
        extra = (1,) * (s.ndim - 2)
        cnt = self.cnt.reshape(self.cnt.shape + extra)
        g = np.where(cnt > 1e-9, s / np.maximum(cnt, 1e-9), 0.0)
        c = (self.cnt > 1e-9).astype(float)
        padw = ((1, 1), (1, 1)) + ((0, 0),) * len(extra)
        for _ in range(blur):  # blur the values where there are some (normalised)
            pg, pc = np.pad(g * c.reshape(c.shape + extra), padw), np.pad(c, 1)
            sg = sum(
                pg[1 + a : 1 + a + n, 1 + b : 1 + b + n] for a in (-1, 0, 1) for b in (-1, 0, 1)
            )
            sc = sum(
                pc[1 + a : 1 + a + n, 1 + b : 1 + b + n] for a in (-1, 0, 1) for b in (-1, 0, 1)
            )
            sce = sc.reshape(sc.shape + extra)
            g = np.where(sce > 0, sg / np.maximum(sce, 1e-9), 0.0)
            c = np.minimum(sc, 1.0)
        self.grid, self.cover = g, c

    def at(self, P):
        ix, iy = self._cells(P)
        return self.grid[ix, iy]

    def covered(self, P):
        ix, iy = self._cells(P)
        return self.cover[ix, iy]


def _cleavage(items, chest, m, k, share=0.9):
    """The skin and cloth between the breasts follow the breasts' inner sides (forward and
    up, never sideways), so no canyon opens between the cups: near the centre line, what
    has little breast weight moves as the breast tissue beside it does."""
    if not chest:
        return
    sides = list(chest.values())
    Bz = float(np.mean([c["m"].B[2] for c in sides]))
    B = np.mean([c["m"].B for c in sides], axis=0)
    N = np.mean([c["m"].N for c in sides], axis=0)
    N /= np.linalg.norm(N)
    field = _Field(m, cell=0.006, span=0.4)
    wsum, moved = {}, False
    for obj, _data, P, Q in items:
        w = sum(c["w"][obj.name] for c in sides)
        wsum[obj.name] = w
        sel = w > 0.05
        if sel.any():
            moved |= bool(np.abs(Q[sel] - P[sel]).max() > 1e-7)
            field.add(P[sel], (Q - P)[sel], (w * w)[sel])
    if field.sum is None or not moved:
        return
    field.finish(5)
    for obj, data, P, Q in items:
        if "_cloth_" not in data["part"]:  # Studio: skin and cloth only, never hair lying there
            continue
        w = np.minimum(wsum[obj.name], 1.0)
        near = 1 - smoothstep(0.012 * k, 0.035 * k, np.abs(P[:, 0]))
        b = (1 - w) * near * smoothstep(Bz - 0.09 * k, Bz - 0.03 * k, P[:, 2])
        b *= smoothstep(-0.05, -0.02, (P - B) @ N) * field.covered(P)
        sel = b > 1e-3
        if not sel.any():
            continue
        D = field.at(P[sel])
        cur = Q[sel] - P[sel]
        D[:, 0] = cur[:, 0]  # never sideways
        Q[sel] += (share * b[sel])[:, None] * (D - cur)


def _apart(items, c):
    """Heavy breasts don't grow into each other: on the curved chest wall they hang
    slightly apart, so most of the lower part's growth towards the centre line turns
    forward and down instead and the lower poles separate. The upper half still meets in the
    cleavage."""
    m = c["m"]
    out = np.array([1.0 if m.B[0] >= 0 else -1.0, 0.0, 0.0])  # away from the centre line
    sink = m.N - 0.6 * m.U  # into the hanging lower part: forward and down
    sink /= np.linalg.norm(sink)
    for obj, _data, P, Q in items:
        w = c["w"][obj.name]
        sel = w > 1e-3
        if not sel.any():
            continue
        d = Q[sel] - P[sel]
        inward = np.minimum(d[:, 0] * out[0], 0.0)  # towards the centre line
        y = m.coords(P[sel])[2]
        share = 0.85 * smoothstep(-0.2, -0.8, y / m.b)  # lower part only
        a = -inward * share * w[sel]
        Q[sel] += a[:, None] * out[None, :] + (0.7 * a)[:, None] * sink[None, :]


def soft_tissue(items, s, frames, legacy=frozenset()):
    """Resting, layers and accessories, on positions items[i][3] (in place). A part in
    `legacy` (chest, belly) keeps its revision 2 shape: it is not rested or spread apart."""
    meshes = [obj for obj, *_ in items]
    phys = _physics_setup(frames, meshes)
    k = frames["lm"]["k"]
    size = s["chest_size"] if "chest" not in legacy else 1.0
    for c in phys["chest"].values():
        if size > 1.0:
            _apart(items, c)
            _rest_on(items, c["surface"], c["depth0"], c["w"])
    mb = frames["belly"]
    if size > 1.0:
        _cleavage(items, phys["chest"], mb, k)
    arm = {obj.name: phys["mesh"][obj.name]["arm"] for obj in meshes}
    belts = phys["belly"]["belts"]
    wb = {
        obj.name: belly_region(P, mb, s, k)
        * (1 - smoothstep(0.3, 0.6, arm[obj.name]))
        * (~belts[obj.name])
        * float("_cloth_" in data["part"])  # Studio: never hair or head parts in front of it
        for obj, data, P, Q in items
    }
    if "belly" not in legacy:
        _rest_on(items, phys["belly"]["surface"], phys["belly"]["depth0"], wb)
    for _obj, _data, P, Q in items:  # squeeze at the centre line, then even out the layers
        Q[:] = P + keep_midline(P, Q - P)
    _layers_as_one(items, frames, keep={o: belts[o] for o in belts})
    _carry(items)


def _layer_grid(items, frames):
    """The sparse 3D grid the layers are averaged on, once per character: per part (body,
    arms) the occupied cells, each cell's 27 neighbours with [1 2 1]-blur weights, and for
    each vertex the 8 cells it reads back from (trilinear, cell centres)."""
    key = tuple(mesh_identity(obj) for obj, data, P, Q in items)
    if _grid_cache.get("key") == key:
        return _grid_cache["value"]
    P = np.concatenate([P for obj, data, P, Q in items])
    arm = np.concatenate([_phys["mesh"][obj.name]["arm"] for obj, *_ in items]) > 0.5
    cell = LAYER_RADIUS / 1.5
    origin = P.min(axis=0) - 3 * cell
    dims = np.ceil((P.max(axis=0) - origin) / cell).astype(np.int64) + 4

    def code(ijk):
        return (ijk[:, 0] * dims[1] + ijk[:, 1]) * dims[2] + ijk[:, 2]

    offsets = np.array([(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)])
    blur = np.prod(np.where(offsets == 0, 0.5, 0.25), axis=1)
    below_neck = P[:, 2] < frames["lm"]["neck"][2]
    outfit = np.concatenate(
        [np.full(len(P_), "_cloth_" in data["part"]) for obj, data, P_, Q in items]
    )
    parts = []
    for part in (False, True):  # body, arms: they don't mix
        sel = np.nonzero(below_neck & outfit & (arm == part))[0]
        if not len(sel):
            continue
        g = (P[sel] - origin) / cell
        own = code(np.floor(g).astype(np.int64))
        cells, vox = np.unique(own, return_inverse=True)
        n = len(cells)

        def find(codes, cells=cells, n=n):  # cell index, or n (an empty cell)
            pos = np.clip(np.searchsorted(cells, codes), 0, n - 1)
            return np.where(cells[pos] == codes, pos, n)

        ijk = np.stack(
            [cells // (dims[1] * dims[2]), (cells // dims[2]) % dims[1], cells % dims[2]], 1
        )
        nb = np.stack([find(code(ijk + o)) for o in offsets], axis=1)
        f = g - 0.5
        j = np.floor(f).astype(np.int64)
        fr = f - j
        corners, weights = [], []
        for o in offsets[(offsets >= 0).all(axis=1)]:
            corners.append(find(code(j + o)))
            weights.append(np.prod(np.where(o == 1, fr, 1 - fr), axis=1))
        parts.append((sel, vox.ravel(), n, nb, np.stack(corners, 1), np.stack(weights, 1)))
    value = (parts, blur)
    _grid_cache["key"], _grid_cache["value"] = key, value
    return value


def _layers_as_one(items, frames, keep=None, passes=2):
    """Everything lying on the skin moves with it: each vertex's change becomes the average
    change of everything within about LAYER_RADIUS of it in the original pose (any mesh;
    larger movements count more, so a little-moved accessory doesn't hold the skin under it
    back). Skin, clothes, trims, frills and jewellery on the surface then move together,
    while surfaces further apart (the front and underside of a breast) keep their own
    motion. Arms and the body don't mix; only the outfit's meshes (body and clothes) take
    part, below the neck (hair and head parts keep their own shape); vertices in
    `keep` (belts and buckles) keep their own change. Averaged on a sparse 3D grid,
    blurred and read back smoothly."""
    D = np.concatenate([Q - P for obj, data, P, Q in items])
    if not (np.abs(D) > 1e-7).any():
        return
    parts, blur = _layer_grid(items, frames)
    fixed = np.concatenate(
        [
            keep.get(obj.name, np.zeros(len(P), dtype=bool))
            if keep
            else np.zeros(len(P), dtype=bool)
            for obj, data, P, Q in items
        ]
    )
    for _ in range(passes):
        new = D.copy()
        for sel, vox, n, nb, corners, weights in parts:
            d = D[sel]
            w = (np.linalg.norm(d, axis=1) + 0.001) * ~fixed[sel]
            acc = np.zeros((n + 1, 4))
            for c in range(3):
                acc[:n, c] = np.bincount(vox, w * d[:, c], minlength=n)
            acc[:n, 3] = np.bincount(vox, w, minlength=n)
            smooth = np.zeros((n + 1, 4))
            for k in range(len(blur)):
                smooth[:n] += blur[k] * acc[nb[:, k]]
            val = np.zeros((len(sel), 4))
            for c in range(corners.shape[1]):
                val += weights[:, c : c + 1] * smooth[corners[:, c]]
            ok = (val[:, 3] > 1e-9) & ~fixed[sel]
            new[sel[ok]] = val[ok, :3] / val[ok, 3:4]
        D = new
    start = 0
    for _obj, _data, P, Q in items:
        Q[:] = P + D[start : start + len(P)]
        start += len(P)


def recompute(context=None):
    scene = bpy.context.scene
    legacy_parts(scene)  # an older scene is migrated (legacy parts) before anything is shaped
    body_repair_api().ensure(scene, refresh=False)
    meshes = [
        o
        for o in shaped_meshes()
        if o.data.shape_keys and REGION_KEY in o.data.shape_keys.key_blocks
    ]
    if not meshes:
        return
    s = {key: getattr(scene, f"ap_{key}") for key in SLIDERS}
    frames = body_frames()
    deltas = skirt_deltas(skeleton(), s["skirt_length"])
    legacy = legacy_parts(scene)
    items, direct, held = [], {}, {}
    shared = chest_shared(meshes, frames) if "chest" not in legacy else {}
    for obj in meshes:
        data = mesh_data(obj)
        data["chest_shared"] = shared.get(obj.name, {})
        P = data["base"]
        butt = butt_displacement(P, data, s, frames["lm"])
        support = butt_support(P, frames["lm"])[:, None]
        if "layers" in legacy:  # revision 2 throughout (an edit made before 1.4): exactly 1.3
            other = displacement(P, data, s, frames, legacy) - butt
            # Smooth separately, then reapply the anatomical boundary. Smoothing a
            # combined field previously leaked butt displacement into thigh rows.
            butt = smooth_field(butt, data) * support
            direct[obj.name] = keep_midline_r2(P, smooth_field(other, data) + butt)
            items.append((obj, data, P, None))
            continue
        growth, region, kept = displacement(P, data, s, frames, legacy, split=True, regions=True)
        d = smooth_field(growth, data)
        if "belly" not in legacy and "_cloth_" in data["part"]:
            # the belly only lightly (its fold under the apron keeps its angle), and only on
            # the outfit's body and clothes: never hair or head parts lying in front of it
            d += smooth_field(grow_belly(P, frames["belly"], s, frames["lm"]["k"]), data, iterations=2)
        d = keep_midline(P, d)
        # The butt (with its gluteal-fold boundary), Studio's region sliders (smoothed over the
        # mesh as in 1.3) and any part still kept from before 1.4 stay out of the soft-tissue
        # passes, which would carry the butt past that boundary, average the region fields on
        # the layer grid into steps (Batch D) or change a kept shape; they are added back
        # afterwards.
        held[obj.name] = (
            smooth_field(butt, data) * support,
            smooth_field(kept, data) + smooth_field(region - butt, data),
        )
        items.append((obj, data, P, P + d))
    if "layers" not in legacy:
        soft_tissue(items, s, frames, legacy)
    for obj, data, P, Q in items:
        if Q is None:
            d = direct[obj.name]  # (the revision 2 field as computed, so the result is 1.3's)
        else:
            butt, kept = held[obj.name]
            d = Q - P + butt + kept
            # with a part kept from before 1.4, its centre-line rule is kept as well
            d = keep_midline_r2(P, d) if legacy else keep_midline(P, d, squeeze=False)
        # Overall fullness after every per-mesh pass (smoothing, centre line): one spatial field,
        # so skin, clothes and accessories at one spot get exactly the same offset (Batch D
        # correction; smoothing it per mesh made it depend on each layer's tessellation)
        d += fullness_displacement(P, data, s, frames["lm"])
        fold = belly_fold(P, frames["belly"], s, frames["lm"]["k"])
        if fold.any():  # flesh only: belts and buckles in front keep their shape
            d += fold * smoothstep(0.5, 0.9, body_fraction(obj))[:, None]
        if deltas:
            d += skirt_displacement(obj, deltas)
        moved = P + d
        inv = data["inv"]
        local = moved @ inv[:3, :3].T + inv[:3, 3]
        obj.data.shape_keys.key_blocks[REGION_KEY].data.foreach_set("co", local.ravel())
        obj.data.update()
    # Revision 2 while every changed part is still kept from before 1.4: Studio 1.3 then opens
    # the edit as its own (it recomputes any other revision on open).
    scene["ap_shape_engine_revision"] = 2 if legacy >= set(LEGACY_PARTS) else SHAPE_ENGINE_REVISION
    torso_api().update(scene)


def legacy_parts(scene):
    """Parts of this scene's shape kept at revision 2 (see ap_modding.shape_engine). A scene
    that was set up before shape engine 3 and never migrated is migrated first (nothing
    reshaped), so no code path can recompute an older edit with the new shapes by accident.

    The stamp ap_shape_engine_revision is 2 exactly while every changed part is kept (the
    geometry is then revision 2 throughout, as Studio 1.3 expects) and 3 otherwise. A stamp
    of 2 with fewer kept parts means Studio 1.3 recomputed the edit after a rollback: its
    geometry is revision 2 again, so every part is kept again."""
    parts = shape_engine.parse_legacy(scene.get(LEGACY_KEY))
    revision = int(scene.get("ap_shape_engine_revision", 0) or 0)
    if parts is None:
        if not scene.ap_ready:
            return set()
        if revision >= SHAPE_ENGINE_REVISION:
            # an incomplete record: keep the saved shape of an edit that came from before 1.4
            parts = set(LEGACY_PARTS) if "ap_shape_engine_migrated_from" in scene else set()
            set_legacy(scene, parts)
            return parts
        migrate_engine(scene)
        return shape_engine.parse_legacy(scene.get(LEGACY_KEY))
    return parts


def normalize_opened(scene):
    """On open only: a stamp of 2 with fewer kept parts means Studio 1.3 recomputed (and
    saved) the edit after a rollback, so its geometry is revision 2 again: every part is kept
    again. (Within a session the stamp lags a slider change until the next recompute.)"""
    parts = shape_engine.parse_legacy(scene.get(LEGACY_KEY))
    revision = int(scene.get("ap_shape_engine_revision", 0) or 0)
    if (parts is not None and revision == 2 and parts != set(LEGACY_PARTS)
            and "ap_shape_engine_migrated_from" in scene):
        set_legacy(scene, LEGACY_PARTS)


def set_legacy(scene, parts):
    scene[LEGACY_KEY] = shape_engine.format_legacy(parts)


def migrate_engine(scene):
    """Bring a scene set up by an earlier editor to shape engine 3 without changing its
    shape. Returns True if the shape must be recomputed (Studio 1.3 recomputed such scenes
    on open as well; with the legacy parts the result is the same). Idempotent: a scene this
    editor already migrated is left as it is."""
    if shape_engine.parse_legacy(scene.get(LEGACY_KEY)) is not None:
        normalize_opened(scene)  # (a record Studio 1.3 left behind)
        return False
    revision = int(scene.get("ap_shape_engine_revision", 0) or 0)
    if revision >= SHAPE_ENGINE_REVISION:  # set up by shape engine 3 itself
        set_legacy(scene, ())
        return False
    present = [k for k in SLIDERS if scene.is_property_set(f"ap_{k}")]
    # Values an upstream 0.9.17 development editor stored under the old names (never a
    # Studio scene). Blender 5 keeps registered values in system properties and other
    # values as custom properties: both are read, migrated and reported.
    old = {}
    system = getattr(scene, "bl_system_properties_get", None)
    stores = [scene] + ([system()] if callable(system) else [])
    for key in RENAMED:
        for store in stores:
            value = store.get(f"ap_{key}") if store is not None else None
            if value is not None:
                old[key] = value
                break
    present += list(old)
    shaped = any(abs(getattr(scene, f"ap_{k}") - spec[1]) > shape_engine.DEFAULT_TOLERANCE
                 for k, spec in SLIDERS.items()) or bool(old)
    legacy, recompute_now = shape_engine.legacy_on_open(revision, present, shaped)
    values, notes = shape_engine.migrate_sliders(old, SLIDERS, LIMITS)
    values = {k: v for k, v in values.items() if not scene.is_property_set(f"ap_{k}")}
    set_slider_values(scene, values, update=False)
    if notes:
        scene["ap_shape_engine_migration_notes"] = "; ".join(notes)
        for note in notes:
            print(f"AP shape engine migration: {note}")
    if scene.ap_chest_size > CHEST_MAX + 1e-6:
        scene.ap_chest_large = True
    set_legacy(scene, legacy)
    scene["ap_shape_engine_migrated_from"] = revision
    scene["ap_shape_engine_revision"] = 2 if legacy >= set(LEGACY_PARTS) else SHAPE_ENGINE_REVISION
    return recompute_now


def note_slider_change(scene, keys):
    """The user changed these controls: a legacy part whose slider moved takes the new shapes.
    (legacy_parts first migrates a scene that was never migrated, so the change is not lost.)"""
    parts = legacy_parts(scene)
    # (also without legacy parts: a belly control switches a 0.9.17 belly to the restored one)
    left = shape_engine.legacy_after_change(parts, keys, ENGINE_PARTS)
    set_legacy(scene, left)
    if left != parts:
        scene["ap_shape_engine_revision"] = 2 if left >= set(LEGACY_PARTS) else SHAPE_ENGINE_REVISION


def _slider_updater(key):
    def update(self, context):
        if not _updating_sliders:
            note_slider_change(self, (key,))
            recompute()

    return update


def _slider_update(self, context):
    if not _updating_sliders:
        recompute()


def set_slider_values(scene, values, update=True):
    """Apply a slider collection with one mesh update instead of one per field."""
    global _updating_sliders
    _updating_sliders += 1
    try:
        for key, value in values.items():
            if key in SLIDERS:
                setattr(scene, f"ap_{key}", value)
    finally:
        _updating_sliders -= 1
    if update and not _updating_sliders:
        recompute()


def _chest_size_update(self, context):
    if not self.ap_chest_large and self.ap_chest_size > CHEST_MAX + 1e-6:
        self.ap_chest_size = CHEST_MAX  # (this runs again, then recomputes)
        return
    if not _updating_sliders:
        note_slider_change(self, ("chest_size",))
        recompute()


def _chest_large_update(self, context):
    if not self.ap_chest_large and self.ap_chest_size > CHEST_MAX + 1e-6 and not _updating_sliders:
        self.ap_chest_size = CHEST_MAX


def _get_chest_size(self):
    return self.ap_chest_size


def _set_chest_size(self, value):
    self.ap_chest_size = value


def ensure_keys(obj):
    if obj.data.shape_keys is None:
        obj.shape_key_add(name="Basis", from_mix=False)
    keys = obj.data.shape_keys.key_blocks
    for name in (REGION_KEY, SCULPT_KEY):
        if name not in keys:
            obj.shape_key_add(name=name, from_mix=False).value = 1.0
    if ORIG_ATTR not in obj.data.attributes:
        attr = obj.data.attributes.new(ORIG_ATTR, "FLOAT_VECTOR", "POINT")
        co = np.empty(len(obj.data.vertices) * 3)
        keys["Basis"].data.foreach_get("co", co)
        attr.data.foreach_set("vector", co)


def _keep_update(self, context):
    self.hide_set(not self.ap_keep)


# =========================================================================== jiggle zones
def bone_name(zone, side):
    return f"AP_{ZONES[zone][0]}_{side}"


def zone_specs():
    """Spring point, direction and area (0..1 per vertex) of every zone side."""
    frames = body_frames()
    lm, k = frames["lm"], frames["lm"]["k"]
    scene = bpy.context.scene
    s = {key: getattr(scene, f"ap_{key}") for key in SLIDERS}
    specs = {}
    for side, sx in (("L", 1.0), ("R", -1.0)):
        m = frames.get(f"chest_{side}")
        if m is None:  # no chest frame: the zone covers nothing
            specs[("bust", side)] = {
                "pivot": lm["spine"],
                "head": lm["spine1"],
                "dir": np.array([0.0, -1.0, 0.0]),
                "mask": lambda P: np.zeros(len(P)),
            }
        else:
            specs[("bust", side)] = {
                "pivot": lm["spine"],  # the upper body sways about the lower spine
                "head": m.B + m.N * 0.5 * m.hmax,
                "dir": m.N,
                "mask": lambda P, m=m, sx=sx: (
                    footprint(P, m, 1.1)
                    * smoothstep(-0.012, 0.012, m.coords(P)[0])
                    * smoothstep(-0.005, 0.01, sx * P[:, 0])
                ),
            }
        b = frames[f"butt_{side}"]
        specs[("butt", side)] = {
            "pivot": lm["upleg"] * [sx, 1, 1],  # the leg swings about the hip joint
            "head": b.B + b.N * 0.06 * k,
            "dir": b.N,
            "mask": lambda P, b=b: footprint(P, b) * smoothstep(-0.01, 0.02, b.coords(P)[0]),
        }
        up, kn = lm["upleg"] * [sx, 1, 1], lm["knee"] * [sx, 1, 1]
        # Chibi bodies have short overall height but relatively thick legs, so height alone
        # can put the entire thigh surface outside the zone.  The upper-leg bone length is
        # a second scale reference that keeps those proportions inside the soft-tissue mask.
        thigh_radius = max(0.14 * k, 0.35 * np.linalg.norm(kn - up))
        specs[("thighs", side)] = {
            "pivot": up,
            # in front of the bone: the leg's stop then also throws the flesh up/down
            "head": up
            + (kn - up) * 0.4
            + np.array([0.0, -0.17 * k * scene.ap_phys_thighs_bounce, 0.0]),
            "dir": unit(np.array([sx * 0.5, 0.85, 0.0])),
            "mask": lambda P, up=up, kn=kn, radius=thigh_radius, sx=sx: thigh_mask(
                P, up, kn, radius, sx
            ),
        }
    belly = frames["belly"]
    bp = belly_params(s, k)
    specs[("belly", "C")] = {
        "pivot": lm["hips"],
        "head": belly.B + belly.N * 0.06 * k + belly.U * (bp["yc"] + 0.01 * k),
        "dir": belly.N,
        "mask": lambda P, m=belly: belly_mask(P, m, k, bp),
    }
    return specs


def _edit_bones(arm, fn):
    was_hidden = arm.hide_get()
    arm.hide_set(False)
    view_layer = bpy.context.view_layer
    prev_active = view_layer.objects.active
    view_layer.objects.active = arm
    prev_mode = bpy.context.object.mode if bpy.context.object else "OBJECT"
    if prev_mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        fn(arm.data.edit_bones)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        view_layer.objects.active = prev_active
        arm.hide_set(was_hidden)


def zone_bones(arm, group):
    """Jiggle bones of a zone side: <group>_<carrier>, one per carrying body bone."""
    prefix = group + "_"
    return [b for b in arm.data.bones if b.name.startswith(prefix)]


def is_body_bone(name):
    return not name.startswith("AP_") and not any(k in name.lower() for k in NON_BODY)


CARRIER_MIN_SHARE = 0.04


def carriers_for(z_by_obj):
    """Body bones carrying a zone's flesh: each vertex's strongest body influence, kept
    when it carries at least 4% of the zone (vertices fall back to their next carrier)."""
    mass = {}
    for obj, z in z_by_obj:
        names, idx, wts = weight_backup(obj)
        body = np.array([is_body_bone(n) for n in names])
        w = np.where(body[idx], wts, 0.0)
        best = np.argmax(w, axis=1)
        for i in np.nonzero((z > 0) & (w.max(axis=1) > 0))[0]:
            name = names[idx[i, best[i]]]
            mass[name] = mass.get(name, 0.0) + float(z[i] * w[i, best[i]])
    total = sum(mass.values())
    return sorted(n for n, v in mass.items() if total and v >= CARRIER_MIN_SHARE * total)


def set_zone_bones(group, spec, carriers, reach=1.0):
    """Create or move the zone side's jiggle bones (children of their carriers) and delete
    bones no longer wanted. Each bone sits on the line from its carrier's joint through
    the zone's spring point from the joint the zone swings about (hip joint for legs and
    butt, hips for the belly), `reach` times as far out (a lever for impacts), a few mm
    apart so the game keeps them as separate points."""
    arm = skeleton()
    mw = model_matrix(arm)
    inv = mw.inverted()
    wanted = {f"{group}_{c}": c for c in carriers}

    def edit(edit_bones):
        for eb in list(edit_bones):
            if eb.name == group or (eb.name.startswith(group + "_") and eb.name not in wanted):
                edit_bones.remove(eb)
        for j, (name, carrier) in enumerate(sorted(wanted.items())):
            parent = edit_bones.get(carrier)
            if parent is None:
                continue
            pivot = spec["pivot"]
            head = pivot + (spec["head"] - pivot) * reach + spec["dir"] * 0.004 * j
            eb = edit_bones.get(name) or edit_bones.new(name)
            eb.head = inv @ Vector(head)
            eb.tail = inv @ Vector(head + spec["dir"] * 0.05)
            eb.parent = parent
            eb.use_connect = False
            eb.use_deform = True

    _edit_bones(arm, edit)


def place_zone_bones(zone):
    """Move an active zone's jiggle bones after its Impact reach changed (weights stay)."""
    scene = bpy.context.scene
    arm = skeleton()
    if arm is None or not getattr(scene, f"ap_jz_{zone}"):
        return
    specs = zone_specs()
    reach = getattr(scene, f"ap_phys_{zone}_reach")
    for side in ZONES[zone][1]:
        group = bone_name(zone, side)
        carriers = [b.parent.name for b in zone_bones(arm, group) if b.parent]
        if carriers:
            set_zone_bones(group, specs[(zone, side)], carriers, reach)


def _reach_update(self, context):
    for zone in ZONES:
        place_zone_bones(zone)


def read_attr(obj, name):
    attr = obj.data.attributes.get(name)
    if attr is None:
        return None
    values = np.empty(len(obj.data.vertices), dtype=np.float32)
    attr.data.foreach_get("value", values)
    return values


W0_SLOTS = 4  # game meshes have at most 4 influences per vertex
W0_NAMES = "ap_w0_names"


def weight_backup(obj):
    """The original (game) skin weights: group names, (n x 4) group indices and weights.
    Stored on the mesh, so jiggle zones can be added and removed any number of times
    without changing them. Older sessions may already have lost weights where a zone had
    full amount (the zone took everything); those vertices take the weights of the
    nearest intact vertex."""
    data = mesh_data(obj)
    if "w0" in data:
        return data["w0"]
    n = len(obj.data.vertices)
    attrs = obj.data.attributes
    idx = np.zeros((n, W0_SLOTS), dtype=np.int32)
    wts = np.zeros((n, W0_SLOTS), dtype=np.float32)
    if W0_NAMES in obj and attrs.get("ap_w0_g0") is not None:
        names = json.loads(obj[W0_NAMES])
        for k in range(W0_SLOTS):
            col_i = np.empty(n, dtype=np.int32)
            col_w = np.empty(n, dtype=np.float32)
            attrs[f"ap_w0_g{k}"].data.foreach_get("value", col_i)
            attrs[f"ap_w0_w{k}"].data.foreach_get("value", col_w)
            idx[:, k], wts[:, k] = col_i, col_w
        data["w0"] = (names, idx, wts)
        return data["w0"]
    names = [g.name for g in obj.vertex_groups]
    ap = {g.index for g in obj.vertex_groups if g.name.startswith("AP_")}
    keep = np.ones(n)
    for attr in attrs:
        if attr.name.startswith("apjw_"):
            w = np.empty(n, dtype=np.float32)
            attr.data.foreach_get("value", w)
            keep *= 1.0 - w
    valid = np.zeros(n, dtype=bool)
    for v in obj.data.vertices:
        i = v.index
        if keep[i] < 1e-3:
            continue
        row = sorted(
            ((g.group, g.weight) for g in v.groups if g.group not in ap), key=lambda x: -x[1]
        )
        row = row[:W0_SLOTS]
        total = sum(w for _, w in row)
        if total <= 1e-6:
            continue
        for k, (g, w) in enumerate(row):
            idx[i, k], wts[i, k] = g, w / total
        valid[i] = True
    bad = np.nonzero(~valid)[0]
    if len(bad) and valid.any():
        source = repair_sources(obj, data, valid)
        idx[bad], wts[bad] = idx[source[bad]], wts[source[bad]]
        print(f"AP Mod Tools: repaired lost skin weights of {len(bad)} vertices in {obj.name}")
    obj[W0_NAMES] = json.dumps(names)
    for k in range(W0_SLOTS):
        for name, kind, col in (
            (f"ap_w0_g{k}", "INT", idx[:, k]),
            (f"ap_w0_w{k}", "FLOAT", wts[:, k]),
        ):
            if attrs.get(name) is not None:
                attrs.remove(attrs[name])
            attrs.new(name, kind, "POINT").data.foreach_set("value", col)
    data["w0"] = (names, idx, wts)
    return data["w0"]


def repair_sources(obj, data, valid):
    """For every vertex: the nearest vertex with intact weights, walking along the surface
    (mesh edges and seam twins), so a thigh vertex never borrows from the skirt above it.
    Vertices on islands without intact weights fall back to the nearest one in space."""
    n = len(obj.data.vertices)
    edges = np.empty(len(obj.data.edges) * 2, dtype=np.int64)
    obj.data.edges.foreach_get("vertices", edges)
    edges = edges.reshape(-1, 2)
    group = data["group"]  # vertices split at UV seams share a position group
    rep = np.full(data["ngroups"], -1, dtype=np.int64)
    rep[group[::-1]] = np.arange(n)[::-1]
    twins = np.stack([np.arange(n), rep[group]], axis=1)
    links = np.concatenate([edges, twins[twins[:, 0] != twins[:, 1]]])
    links = np.concatenate([links, links[:, ::-1]])
    links = links[np.argsort(links[:, 0], kind="stable")]
    starts = np.searchsorted(links[:, 0], np.arange(n + 1))
    source = np.where(valid, np.arange(n), -1)
    frontier = list(np.nonzero(valid)[0])
    while frontier:
        nxt = []
        for v in frontier:
            for u in links[starts[v] : starts[v + 1], 1]:
                if source[u] < 0:
                    source[u] = source[v]
                    nxt.append(u)
        frontier = nxt
    left = np.nonzero(source < 0)[0]
    if len(left):
        from mathutils.kdtree import KDTree

        good = np.nonzero(valid)[0]
        tree = KDTree(len(good))
        for j, i in enumerate(good):
            tree.insert(data["base"][i], j)
        tree.balance()
        for i in left:
            source[i] = good[tree.find(data["base"][i])[1]]
    return source


def split_info(obj):
    """Active zone sides of a mesh: [(share z per vertex, {carrier group: jiggle group})]."""
    arm = skeleton()
    groups = obj.vertex_groups
    out = []
    for name in [a.name for a in obj.data.attributes if a.name.startswith("apjw_")]:
        pairs = {}
        for b in zone_bones(arm, name[5:]):
            carrier = groups.get(b.parent.name) if b.parent else None
            if carrier is None:
                continue
            jiggle = groups.get(b.name) or groups.new(name=b.name)
            pairs[carrier.index] = jiggle.index
        if pairs:
            out.append((read_attr(obj, name), pairs))
    return out


def rebuild_weights(obj, verts):
    """Skin weights of `verts`: the original weights, except that each active zone moves
    z of the vertex's strongest carrier's weight onto that carrier's jiggle bone (the same
    rule the mod builder uses in the game)."""
    names, idx, wts = weight_backup(obj)
    groups = obj.vertex_groups
    current = [groups.get(name) for name in names]
    splits = split_info(obj)
    jiggle_groups = {j for _, pairs in splits for j in pairs.values()}
    ap = {g.index for g in groups if g.name.startswith("AP_")}
    for i in verts:
        i = int(i)
        orig = {}
        for k in range(W0_SLOTS):
            g = current[idx[i, k]] if wts[i, k] > 0 else None
            if g is not None:
                orig[g.index] = orig.get(g.index, 0.0) + float(wts[i, k])
        takes, load = [], {}
        for z, pairs in splits:
            zi = float(z[i])
            cands = [g for g in orig if g in pairs]
            if zi <= 0 or not cands:
                continue
            c = max(cands, key=orig.get)
            takes.append((c, pairs[c], zi))
            load[c] = load.get(c, 0.0) + zi
        final = dict(orig)
        for c, j, zi in takes:
            moved = orig[c] * zi / max(load[c], 1.0)
            final[c] -= moved
            final[j] = final.get(j, 0.0) + moved
        member = set()
        for g in obj.data.vertices[i].groups:
            member.add(g.group)
            if g.group in jiggle_groups or g.group not in ap:
                g.weight = max(final.get(g.group, 0.0), 0.0)
        for gi, w in final.items():
            if gi not in member and w > 0:
                groups[gi].add([i], w, "REPLACE")


def drop_zone_groups(obj, group, keep=()):
    """Remove a zone side's vertex groups (old single-bone ones too) except `keep`."""
    for g in list(obj.vertex_groups):
        if g.name == group or (g.name.startswith(group + "_") and g.name not in keep):
            obj.vertex_groups.remove(g)


def legacy_zones():
    """Zones made by add-on 0.3/0.4 (one bone named like the zone side)."""
    arm = skeleton()
    return [
        zone
        for zone, (_, sides, _) in ZONES.items()
        if arm and any(bone_name(zone, s) in arm.data.bones for s in sides)
    ]


NON_BODY = ("cloth", "skirt", "hair", "tail", "ear", "weapon", "sleeve", "ribbon", "cape", "furry")


def body_fraction(obj):
    """Share of each vertex's original skinning that comes from body bones. Cloth, hair and
    tail bones already have their own physics in the game, so jiggle zones leave them."""
    data = mesh_data(obj)
    if "body_frac" in data:
        return data["body_frac"]
    names, idx, wts = weight_backup(obj)
    is_body = np.array(
        [not any(k in n.lower() for k in NON_BODY) and not n.startswith("AP_") for n in names]
    )
    body = (wts * is_body[idx]).sum(axis=1)
    total = wts.sum(axis=1)
    data["body_frac"] = np.where(total > 0, body / np.maximum(total, 1e-9), 0.0)
    return data["body_frac"]


def apply_zone(zone):
    """(Re)build a zone: share per vertex (amount x area), carriers, jiggle bones, weights."""
    scene = bpy.context.scene
    amount = getattr(scene, f"ap_ja_{zone}")
    specs = zone_specs()
    meshes = shaped_meshes()
    for obj in meshes:
        weight_backup(obj)  # before anything changes
    count = 0
    for side in ZONES[zone][1]:
        group = bone_name(zone, side)
        spec = specs[(zone, side)]
        z_by_obj = []
        for obj in meshes:  # the outfit mesh holds the body; hair and head never jiggle
            mask = spec["mask"](mesh_data(obj)["base"])
            z = amount * mask
            if "_cloth_" not in obj.get("ap_part", ""):
                mask = np.zeros_like(mask)
                z = np.zeros_like(z)
            # Intensity controls only how much weight moves to the jiggle bone.  Applying
            # the footprint cutoff after intensity made low settings progressively lose
            # vertices and, on smaller bodies, every viable carrier bone.
            z_by_obj.append((obj, np.where(mask > 0.005, z, 0.0).astype(np.float32)))
        carriers = carriers_for(z_by_obj)
        wanted = {f"{group}_{c}" for c in carriers}
        touched = []
        for obj, z in z_by_obj:
            old = read_attr(obj, f"apjw_{group}")
            affected = z > 0 if old is None else (z > 0) | (old > 0)
            if old is not None:
                obj.data.attributes.remove(obj.data.attributes[f"apjw_{group}"])
            drop_zone_groups(obj, group, keep=wanted)
            obj.data.attributes.new(f"apjw_{group}", "FLOAT", "POINT").data.foreach_set("value", z)
            touched.append((obj, np.nonzero(affected)[0]))
            count += int((z > 0).sum())
        set_zone_bones(group, spec, carriers, getattr(scene, f"ap_phys_{zone}_reach"))
        for obj, verts in touched:
            rebuild_weights(obj, verts)
    return count


def remove_zone(zone):
    meshes = shaped_meshes()
    for obj in meshes:
        weight_backup(obj)
    for side in ZONES[zone][1]:
        group = bone_name(zone, side)
        for obj in meshes:
            old = read_attr(obj, f"apjw_{group}")
            if old is not None:
                obj.data.attributes.remove(obj.data.attributes[f"apjw_{group}"])
            drop_zone_groups(obj, group)
            if old is not None:
                rebuild_weights(obj, np.nonzero(old > 0)[0])
        set_zone_bones(group, None, [])


def migrate_zones():
    """Rebuild zones made by older versions of the add-on with anchored jiggle bones."""
    scene = bpy.context.scene
    for zone in legacy_zones():
        if getattr(scene, f"ap_jz_{zone}"):
            apply_zone(zone)
        else:
            remove_zone(zone)


def _amount_update(self, context):
    for zone in ZONES:
        if getattr(self, f"ap_jz_{zone}"):
            apply_zone(zone)


SKIRT_MASK = "AP_view_skirt"
SKIRT_MODIFIER = "AP hide skirt"


def removable_bone(name, keyword):
    low = name.lower()
    return keyword in low and not (keyword == "tail" and "hair" in low)  # not ponytails


def _hide_skirt_update(self, context):
    """Hide skirt/tail in Blender (a Mask modifier). "Hide skirt" is for viewing only;
    "Remove ... in game" also removes them in the game (the same vertices: 30% or more on
    skirt/tail bones)."""
    hidden = [
        k
        for k, on in (
            ("skirt", self.ap_hide_skirt or self.ap_remove_skirt),
            ("tail", self.ap_remove_tail),
        )
        if on
    ]
    for obj in shaped_meshes():
        modifier = obj.modifiers.get(SKIRT_MODIFIER)
        group = obj.vertex_groups.get(SKIRT_MASK)
        if group is not None:
            obj.vertex_groups.remove(group)
        if hidden:
            names, idx, wts = weight_backup(obj)
            hit = np.array([any(removable_bone(n, k) for k in hidden) for n in names])
            share = (wts * hit[idx]).sum(axis=1)
            group = obj.vertex_groups.new(name=SKIRT_MASK)
            group.add([int(i) for i in np.nonzero(share >= 0.3)[0]], 1.0, "REPLACE")
            if modifier is None:
                modifier = obj.modifiers.new(SKIRT_MODIFIER, "MASK")
                modifier.invert_vertex_group = True
            modifier.vertex_group = SKIRT_MASK
        if modifier is not None:
            modifier.show_viewport = modifier.show_render = bool(hidden)
    body_repair_api().ensure(self)


# =========================================================================== motion preview
def physics_params(scene, part):
    return {key: getattr(scene, f"ap_phys_{part}_{key}") for key in PHYSICS}


def game_physics(scene, part, keys=None):
    """mod.json settings of a part (Blender-only settings such as reach left out)."""
    return {
        PHYSICS[k][3]: getattr(scene, f"ap_phys_{part}_{k}")
        for k in (keys or PHYSICS)
        if PHYSICS[k][3]
    }


def spring_feel(spring, damping):
    """What the spring settings look like: shakes per second and time to settle."""
    keep = 1.0 - min(damping, 0.999)
    if keep >= 0.999999:
        settle = "never settles"
    else:
        seconds = math.log(0.1) / (GAME_STEPS * math.log(math.sqrt(keep)))
        settle = f"settles in {seconds:.2f} s"
    c = (2.0 - damping - spring) / (2.0 * math.sqrt(keep))
    if c >= 1.0:
        return f"no bounce (one soft sway), {settle}"
    return f"about {math.acos(c) * GAME_STEPS / (2 * math.pi):.0f} shakes per second, {settle}"


GAME_STEPS = 90.0  # MagicaCloth2 simulation steps per second (the game's setting)


def simulate(base, fps, p, axis=None):
    """The game's BoneSpring steps for one jiggle point following `base` (F x 3, metres,
    sampled at `fps`), always at the game's 90 steps per second, so slow motion shows the
    same movement. Per step: speed *= 1 - damping; (1 - sway) of the body's own movement
    moves the point rigidly; it is pulled back by `spring`; it stays within `travel` of
    rest, and within travel * limit along `axis` (F x 3, the zone's limited direction).
    Returns the offsets the game shows at each frame: `strength` of the simulated ones."""
    frames = len(base)
    steps = int(math.ceil((frames - 1) / fps * GAME_STEPS)) + 1
    ft = np.minimum(np.arange(steps) * fps / GAME_STEPS, frames - 1)
    f0 = np.floor(ft).astype(int)
    f1 = np.minimum(f0 + 1, frames - 1)
    a = (ft - f0)[:, None]
    b_steps = base[f0] * (1 - a) + base[f1] * a
    along_max = p["travel"] * p.get("limit", 1.0)
    ax = None
    if axis is not None and along_max < p["travel"]:
        ax = axis[f0] * (1 - a) + axis[f1] * a
        ax /= np.linalg.norm(ax, axis=1, keepdims=True)
    pull, keep, carry = p["spring"], 1 - min(p["damping"], 0.999), 1 - p["sway"]
    grav = np.array([0.0, 0.0, -p["gravity"]]) / GAME_STEPS**2
    travel = p["travel"]
    pos = b_steps[0].copy()
    prev = pos.copy()
    last = pos.copy()
    sim = np.zeros_like(b_steps)
    for k in range(steps):
        b = b_steps[k]
        move = (b - last) * carry
        last = b
        pos += move
        prev += move
        vel = (pos - prev) * keep
        prev = pos.copy()
        pos = pos + vel + grav
        pos += (b - pos) * pull
        off = pos - b
        if ax is not None:
            along = float(off @ ax[k])
            if abs(along) > along_max:
                off = off - ax[k] * (along - math.copysign(along_max, along))
        dist = np.linalg.norm(off)
        if dist > travel:
            off = off / dist * travel
        pos = b + off
        sim[k] = off
    st = np.arange(frames) / fps * GAME_STEPS
    k0 = np.minimum(np.floor(st).astype(int), steps - 1)
    k1 = np.minimum(k0 + 1, steps - 1)
    w = (st - k0)[:, None]
    return (sim[k0] * (1 - w) + sim[k1] * w) * p["strength"]


def rest_matrices(arm):
    return {b.name: np.array(b.matrix_local) for b in arm.data.bones}


def _rotation_between(source, target):
    """Smallest 3x3 rotation taking one direction to another."""
    a, b = unit(np.asarray(source, dtype=float)), unit(np.asarray(target, dtype=float))
    v = np.cross(a, b)
    c = float(np.clip(a @ b, -1.0, 1.0))
    s = np.linalg.norm(v)
    if s < 1e-8:
        if c > 0:
            return np.eye(3)
        helper = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.8 else np.array([0.0, 1.0, 0.0])
        v = unit(np.cross(a, helper))
        return -np.eye(3) + 2.0 * np.outer(v, v)
    k = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return np.eye(3) + k + k @ k * ((1.0 - c) / (s * s))


def normalize_target_orientation(poses, rest):
    """Align a globally sideways source clip without changing its articulated pose."""
    if "Hips" not in poses or "Head" not in poses:
        return poses
    rest_axis = rest["Head"][:3, 3] - rest["Hips"][:3, 3]
    first_axis = poses["Head"][0, :3, 3] - poses["Hips"][0, :3, 3]
    if unit(rest_axis) @ unit(first_axis) >= 0.5:
        return poses
    turn = _rotation_between(first_axis, rest_axis)
    pivots = poses["Hips"][:, :3, 3].copy()
    for name, mats in list(poses.items()):
        fixed = mats.copy()
        fixed[:, :3, 3] = np.einsum("ij,fj->fi", turn, fixed[:, :3, 3] - pivots) + pivots
        fixed[:, :3, :3] = np.einsum("ij,fjk->fik", turn, fixed[:, :3, :3])
        poses[name] = fixed
    return poses


def motion_poses(arm, motion, loops):
    """Map each source bone's world-space animation delta onto the target rest pose.

    The exported game matrices use a common world basis. Rebuilding them recursively as
    local deltas changes the axes of articulated bones: forward leg motion becomes lateral
    motion, and arms inherit leg-like rotations. Preserve the proven per-bone world delta,
    then apply one rigid whole-body correction only when a clip is globally sideways (the
    body-01 case). That correction cannot distort the pose or swap limb axes.
    """
    rest = rest_matrices(arm)
    names = [str(n) for n in motion["names"]]
    index = {n: i for i, n in enumerate(names)}
    world = np.tile(motion["world"], (loops, 1, 1, 1))
    frames = len(world)
    poses = {}
    order = []

    def visit(bone):
        order.append(bone)
        for child in bone.children:
            visit(child)

    for bone in arm.data.bones:
        if bone.parent is None:
            visit(bone)
    for bone in order:
        i = index.get(bone.name)
        if i is not None:
            source_rest = C @ motion["rest_world"][i] @ C_INV
            source_anim = np.einsum("ij,fjk,kl->fil", C, world[:, i], C_INV)
            poses[bone.name] = source_anim @ np.linalg.inv(source_rest) @ rest[bone.name]
        elif bone.parent is not None and bone.parent.name in poses:
            rel = np.linalg.inv(rest[bone.parent.name]) @ rest[bone.name]
            poses[bone.name] = poses[bone.parent.name] @ rel
        else:
            poses[bone.name] = np.tile(rest[bone.name], (frames, 1, 1))
    return normalize_target_orientation(poses, rest), frames, order


def validate_poses(poses, rest):
    """Reject a broken retarget instead of writing a sideways/detached preview action."""
    if not poses or any(not np.isfinite(mats).all() for mats in poses.values()):
        raise ValueError("Motion contains invalid transforms")
    if "Hips" not in poses or "Head" not in poses:
        return
    rest_axis = rest["Head"][:3, 3] - rest["Hips"][:3, 3]
    rest_height = np.linalg.norm(rest_axis)
    if rest_height < 1e-5:
        return
    axis = poses["Head"][:, :3, 3] - poses["Hips"][:, :3, 3]
    distance = np.linalg.norm(axis, axis=1)
    upright = axis @ unit(rest_axis) / np.maximum(distance, 1e-9)
    if distance.min() < 0.55 * rest_height or distance.max() > 1.55 * rest_height:
        raise ValueError("Motion separates the head from the body")
    # A jump/evade may intentionally turn later; the first frame is the retarget sanity
    # check that catches the body-01 sideways-at-open failure.
    if upright[0] < 0.2:
        raise ValueError("Motion retarget starts away from this body's rest orientation")


TEST_MOTIONS = {
    "BOUNCE": ("Test: gentle bounce", "Soft up-down bob, like walking in place"),
    "SWAY": ("Test: hip sway", "Hips sway side to side (good for thighs and butt)"),
    "LAND": ("Test: jump down and land", "Short fall, landing, then standing still to settle"),
    "STOP": ("Test: run and stop", "Runs forward and stops suddenly"),
    "HOP": ("Test: hop", "Fast hops with hard landings"),
    "SHAKE": ("Test: twist", "Quick left-right twist"),
}


def test_motion(arm, kind, fps):
    """Procedural whole-body test motions (armature space, Z up, front -Y)."""
    rest = rest_matrices(arm)
    seconds = 4.0
    frames = int(fps * seconds)
    t = np.arange(frames) / fps
    offsets = np.tile(np.eye(4), (frames, 1, 1))
    hips = rest.get("Hips", np.eye(4))[:3, 3]

    def about(axis, ang):  # rotation about the hips, per frame
        c, s = np.cos(ang), np.sin(ang)
        rot = np.tile(np.eye(4), (frames, 1, 1))
        i, j = {"z": (0, 1), "y": (2, 0)}[axis]
        rot[:, i, i], rot[:, i, j], rot[:, j, i], rot[:, j, j] = c, -s, s, c
        pivot, back = np.eye(4), np.eye(4)
        pivot[:3, 3], back[:3, 3] = hips, -hips
        return pivot @ rot @ back

    if kind == "HOP":
        offsets[:, 2, 3] = 0.09 * np.abs(np.sin(np.pi * 1.6 * t))
    elif kind == "SHAKE":
        offsets = about("z", np.radians(14) * np.sin(2 * np.pi * 1.3 * t))
        offsets[:, 2, 3] += 0.03 * np.abs(np.sin(2 * np.pi * 2.6 * t))
    elif kind == "BOUNCE":
        offsets[:, 2, 3] = 0.03 * (1 - np.cos(2 * np.pi * 1.5 * t)) / 2
    elif kind == "SWAY":
        offsets = about("y", np.radians(4) * np.sin(2 * np.pi * 0.9 * t))
        offsets[:, 0, 3] += 0.045 * np.sin(2 * np.pi * 0.9 * t)
    elif kind == "LAND":
        g, h = 9.81, 0.35
        t_land = math.sqrt(2 * h / g)
        z = np.where(t < t_land, h - 0.5 * g * t**2, 0.0)
        after = np.clip(t - t_land, 0, None)
        z -= 0.06 * np.sin(np.pi * np.clip(after / 0.35, 0, 1)) * (t >= t_land)  # knees give
        offsets[:, 2, 3] = z
    elif kind == "STOP":
        v, t_stop, brake = 2.5, 1.4, 0.12
        ramp = np.clip(t / 0.5, 0, 1)
        speed = v * ramp * ramp * (3 - 2 * ramp) * np.clip((t_stop + brake - t) / brake, 0, 1)
        offsets[:, 1, 3] = -np.cumsum(speed) / fps  # forward is -Y
    poses = {name: offsets @ m for name, m in rest.items()}
    order = []

    def visit(bone):
        order.append(bone)
        for child in bone.children:
            visit(child)

    for bone in arm.data.bones:
        if bone.parent is None:
            visit(bone)
    return poses, frames, order


def jiggle_bones(arm, scene):
    """(bone, physics part) for the chest and every active zone's jiggle bones."""
    out = [(n, "chest") for n in ("LeftInnerBreast", "RightInnerBreast") if n in arm.data.bones]
    for zone, (_, sides, _) in ZONES.items():
        if getattr(scene, f"ap_jz_{zone}"):
            for s in sides:
                out += [(b.name, zone) for b in zone_bones(arm, bone_name(zone, s))]
    return out


def _quats(rot):
    """(F x 3 x 3) rotation matrices -> (F x 4) unit quaternions (w, x, y, z), sign-continuous.
    Shepperd's method: robust for any angle (bones pointing down are ~180 degrees turned)."""
    m = rot
    tr = m[:, 0, 0] + m[:, 1, 1] + m[:, 2, 2]
    q = np.empty((len(m), 4))
    cases = (
        tr > 0,
        (m[:, 0, 0] >= m[:, 1, 1]) & (m[:, 0, 0] >= m[:, 2, 2]),
        m[:, 1, 1] >= m[:, 2, 2],
    )
    done = np.zeros(len(m), dtype=bool)
    for c, pick in enumerate(cases + (np.ones(len(m), dtype=bool),)):
        sel = pick & ~done
        done |= sel
        if not sel.any():
            continue
        r = m[sel]
        if c == 0:
            s = np.sqrt(1 + tr[sel]) * 2
            vals = (
                0.25 * s,
                (r[:, 2, 1] - r[:, 1, 2]) / s,
                (r[:, 0, 2] - r[:, 2, 0]) / s,
                (r[:, 1, 0] - r[:, 0, 1]) / s,
            )
        elif c == 1:
            s = np.sqrt(np.maximum(1 + r[:, 0, 0] - r[:, 1, 1] - r[:, 2, 2], 1e-12)) * 2
            vals = (
                (r[:, 2, 1] - r[:, 1, 2]) / s,
                0.25 * s,
                (r[:, 0, 1] + r[:, 1, 0]) / s,
                (r[:, 0, 2] + r[:, 2, 0]) / s,
            )
        elif c == 2:
            s = np.sqrt(np.maximum(1 + r[:, 1, 1] - r[:, 0, 0] - r[:, 2, 2], 1e-12)) * 2
            vals = (
                (r[:, 0, 2] - r[:, 2, 0]) / s,
                (r[:, 0, 1] + r[:, 1, 0]) / s,
                0.25 * s,
                (r[:, 1, 2] + r[:, 2, 1]) / s,
            )
        else:
            s = np.sqrt(np.maximum(1 + r[:, 2, 2] - r[:, 0, 0] - r[:, 1, 1], 1e-12)) * 2
            vals = (
                (r[:, 1, 0] - r[:, 0, 1]) / s,
                (r[:, 0, 2] + r[:, 2, 0]) / s,
                (r[:, 1, 2] + r[:, 2, 1]) / s,
                0.25 * s,
            )
        q[sel] = np.stack(vals, axis=1)
    q /= np.linalg.norm(q, axis=1, keepdims=True)
    for f in range(1, len(q)):
        if q[f] @ q[f - 1] < 0:
            q[f] = -q[f]
    return q


def _rotations(q):
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    return np.stack(
        [
            np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], 1),
            np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], 1),
            np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], 1),
        ],
        axis=1,
    )


def resample(mats, times):
    """Pose matrices (F x 4 x 4) at fractional frame positions (rotation by normalised
    quaternion blend, translation and scale linearly)."""
    f0 = np.floor(times).astype(int)
    f1 = np.minimum(f0 + 1, len(mats) - 1)
    a = (times - f0)[:, None]
    scale = np.linalg.norm(mats[:, :3, :3], axis=1)  # column lengths
    q = _quats(mats[:, :3, :3] / scale[:, None, :])
    qi = q[f0] * (1 - a) + q[f1] * a
    qi /= np.linalg.norm(qi, axis=1, keepdims=True)
    out = np.tile(np.eye(4), (len(times), 1, 1))
    out[:, :3, :3] = _rotations(qi) * (scale[f0] * (1 - a) + scale[f1] * a)[:, None, :]
    out[:, :3, 3] = mats[f0, :3, 3] * (1 - a) + mats[f1, :3, 3] * a
    return out


def bake_preview(arm, scene, motion_key):
    fps = 30.0
    if motion_key in TEST_MOTIONS:
        poses, frames, order = test_motion(arm, motion_key, fps)
    else:
        motion = _motions[motion_key]
        fps = float(motion["fps"])
        world = motion["world"]
        if np.abs(world[0, :, :3, 3] - world[-1, :, :3, 3]).max() < 0.03:  # a loop
            loops = max(1, int(math.ceil(4.0 * fps / len(world))))
        else:  # a one-off action: play once, then hold the last pose so the jiggle settles
            hold = np.repeat(world[-1:], int(1.5 * fps), axis=0)
            motion = dict(motion, world=np.concatenate([world, hold]))
            loops = 1
        poses, frames, order = motion_poses(arm, motion, loops)
    validate_poses(poses, rest_matrices(arm))
    speed = scene.ap_preview_speed
    if speed < 0.999:  # slow motion: same physics, sampled finer, played at the same fps
        out_frames = int(round((frames - 1) / speed)) + 1
        times = np.minimum(np.arange(out_frames) * speed, frames - 1)
        poses = {name: resample(m, times) for name, m in poses.items()}
        frames = out_frames
    sim_fps = fps / speed if speed < 0.999 else fps
    rest = rest_matrices(arm)
    animated = dict(poses)  # poses before jiggle: children stay relative to these
    for name, part in jiggle_bones(arm, scene):
        params = physics_params(scene, part)
        if part == "chest":
            params["limit"] = 1.0
        axis = None
        parent = arm.data.bones[name].parent
        if parent is not None and parent.name in animated and params["limit"] < 1.0:
            turn = animated[parent.name][:, :3, :3] @ np.linalg.inv(rest[parent.name][:3, :3])
            axis = turn @ np.array(LIMIT_AXES[getattr(scene, f"ap_phys_{part}_axis")][0])
            axis /= np.linalg.norm(axis, axis=1, keepdims=True)
        offsets = simulate(poses[name][:, :3, 3], sim_fps, params, axis)
        poses[name] = poses[name].copy()
        poses[name][:, :3, 3] += offsets
    basis = {}
    for bone in order:
        pose = poses[bone.name]
        if bone.parent is None:
            basis[bone.name] = np.linalg.inv(rest[bone.name]) @ pose
        else:
            rel = np.linalg.inv(rest[bone.name]) @ rest[bone.parent.name]
            basis[bone.name] = rel @ np.linalg.inv(animated[bone.parent.name]) @ pose
    write_action(arm, "AP_preview", basis, frames)
    scene.render.fps = int(round(fps))
    scene.frame_start, scene.frame_end = 1, frames
    scene.frame_set(1)
    return frames


def _channelbag(action, arm):
    if hasattr(action, "layers"):  # Blender 4.4+ layered actions
        slot = action.slots.new(id_type="OBJECT", name=arm.name)
        layer = action.layers.new("Layer")
        strip = layer.strips.new(type="KEYFRAME")
        return strip.channelbag(slot, ensure=True), slot
    return action, None


def write_action(arm, name, basis, frames):
    old = bpy.data.actions.get(name)
    if old:
        bpy.data.actions.remove(old)
    action = bpy.data.actions.new(name)
    bag, slot = _channelbag(action, arm)
    xs = np.arange(1, frames + 1, dtype=np.float64)
    for bone_name_, mats in basis.items():
        pb = arm.pose.bones.get(bone_name_)
        if pb is None:
            continue
        pb.rotation_mode = "QUATERNION"
        locs, quats, scales = [], [], []
        prev = None
        for m in mats:
            loc, rot, sca = Matrix(m.tolist()).decompose()
            q = np.array([rot.w, rot.x, rot.y, rot.z])
            if prev is not None and q.dot(prev) < 0:
                q = -q
            prev = q
            locs.append(loc)
            quats.append(q)
            scales.append(sca)
        channels = (
            ("location", np.array(locs)),
            ("rotation_quaternion", np.array(quats)),
            ("scale", np.array(scales)),
        )
        for prop, values in channels:
            path = f'pose.bones["{bone_name_}"].{prop}'
            for i in range(values.shape[1]):
                fc = bag.fcurves.new(path, index=i)
                fc.keyframe_points.add(frames)
                co = np.empty(frames * 2)
                co[0::2], co[1::2] = xs, values[:, i]
                fc.keyframe_points.foreach_set("co", co)
                fc.keyframe_points.foreach_set("interpolation", [1] * frames)  # LINEAR
                fc.update()
    arm.animation_data_create()
    arm.animation_data.action = action
    if slot is not None:
        arm.animation_data.action_slot = slot


def stop_preview(arm):
    if arm is None:
        return
    if arm.animation_data and arm.animation_data.action:
        if arm.animation_data.action.name != "AP_preview":
            return
        arm.animation_data.action = None
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    action = bpy.data.actions.get("AP_preview")
    if action:
        bpy.data.actions.remove(action)


def load_motions(directory):
    _motions.clear()
    _motion_items.clear()
    for path in sorted(glob.glob(os.path.join(directory, "**", "*.npz"), recursive=True)):
        data = np.load(path)
        if "world" not in data:
            continue
        key = os.path.splitext(os.path.basename(path))[0]
        _motions[key] = {k: data[k] for k in ("names", "rest_world", "world", "fps")}
    return len(_motions)


GAME_FIRST = ("Walk", "SlowWalk_Loop", "Run", "FastRun", "RunStart", "Idle", "Jump")


def autoload_motions(reload=False):
    """Load the game motions from the panel's motion folder (exported with `apmod motions`)."""
    scene = bpy.context.scene
    if scene is None or not bpy.data.filepath or (_motions and not reload):
        return len(_motions)
    folder = bpy.path.abspath(scene.ap_motion_dir)
    if not os.path.isdir(folder):
        _motions.clear()
        return 0
    return load_motions(folder)


@bpy.app.handlers.persistent
def _on_file_loaded(_dummy=None):
    _proportion_cache.clear()
    global _capabilities
    for cache in (_cache, _phys, _shared_cache, _grid_cache):
        cache.clear()
    _capabilities = None
    stop_preview(skeleton())
    autoload_motions(reload=True)
    scene = bpy.context.scene
    if getattr(scene, "ap_chest_size", 1.0) > CHEST_MAX + 1e-6:
        scene.ap_chest_large = True
    # a Studio 1.0-1.3 edit opened directly: record its legacy parts before any slider moves
    # (nothing is reshaped; older scenes are handled by the editor, which recomputes them)
    if getattr(scene, "ap_ready", False) and int(scene.get("ap_shape_engine_revision", 0) or 0) == 2:
        migrate_engine(scene)  # (or normalizes a record Studio 1.3 left behind)


def _autoload_soon():
    autoload_motions()
    return None  # once


def _motion_enum(self, context):
    _motion_items.clear()
    ranked = sorted(_motions, key=lambda k: (GAME_FIRST.index(k) if k in GAME_FIRST else 99, k))
    for key in ranked:
        _motion_items.append((key, f"Game: {key}", f"The game's own {key} animation"))
    for key, (label, desc) in TEST_MOTIONS.items():
        _motion_items.append((key, label, desc))
    return _motion_items


# =========================================================================== export
def to_game(points):
    """Blender world (Z up, front -Y) -> game mesh space (Unity: Y up, left-handed)."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    return np.stack([-points[:, 0], points[:, 2], -points[:, 1]], axis=1).astype(np.float32)


def remember_meshes(scene):
    """Every game mesh this scene has had (so a deleted one can still be removed)."""
    known = {(e["part"], e["mesh"]): e for e in json.loads(scene.get(MESH_REGISTRY, "[]"))}
    for obj in game_meshes():
        if obj.get("ap_body_repair"):
            continue
        known[(obj["ap_part"], obj["ap_mesh_name"])] = {
            "part": obj["ap_part"],
            "mesh": obj["ap_mesh_name"],
            "mesh_cab": obj.get("ap_mesh_cab"),
            "mesh_path_id": str(obj.get("ap_mesh_path_id")),
            "vertex_count": int(obj.get("ap_vertex_count", 0)),
        }
    scene[MESH_REGISTRY] = json.dumps(list(known.values()))
    return list(known.values())


def export_mod(name, out_root, staged=None, source_blend=None):
    """Write the edit for the builder. With `staged`, write only that folder and leave the
    commit to the caller (Studio's persistent edits); otherwise replace <out_root>/<name>."""
    scene = bpy.context.scene
    arm = skeleton()
    prepare_height(scene)
    body_repair_api().ensure(scene)
    torso_api().update(scene)
    migrate_zones()
    masks = [
        m
        for o in game_meshes()
        for m in o.modifiers
        if m.name == SKIRT_MODIFIER and m.show_viewport
    ]
    for m in masks:  # hidden skirt: export the real vertices
        m.show_viewport = False
    old_pose = arm.data.pose_position
    arm.data.pose_position = "REST"
    bpy.context.view_layer.update()
    depsgraph = bpy.context.evaluated_depsgraph_get()
    final = os.path.join(out_root, name)
    out = staged or final + ".saving"  # written here first; the old edit stays whole until the end
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    edits, parts = [], set()
    body_repairs = []
    known = remember_meshes(scene)
    present = {(o["ap_part"], o["ap_mesh_name"]) for o in game_meshes()}
    for entry in known:  # game meshes deleted in Blender: remove them in the game too
        if (entry["part"], entry["mesh"]) not in present:
            parts.add(entry["part"])
            edits.append({**entry, "action": "remove"})
    zone_groups = [
        (zone, side, bone_name(zone, side))
        for zone, (_, sides, _) in ZONES.items()
        if getattr(scene, f"ap_jz_{zone}")
        for side in sides
        if zone_bones(arm, bone_name(zone, side))
    ]
    try:
        for obj in game_meshes():
            parts.add(obj["ap_part"])
            if obj.get("ap_body_repair"):
                patch = body_repair_api().export_patch(obj, depsgraph, out)
                if patch is not None:
                    body_repairs.append(patch)
                continue
            entry = {
                "part": obj["ap_part"],
                "mesh": obj["ap_mesh_name"],
                "mesh_cab": obj.get("ap_mesh_cab"),
                "mesh_path_id": str(obj.get("ap_mesh_path_id")),
                "vertex_count": int(obj.get("ap_vertex_count", 0)),
            }
            if not obj.ap_keep:
                edits.append({**entry, "action": "remove"})
                continue
            if ORIG_ATTR not in obj.data.attributes:
                continue
            m = np.array(model_matrix(obj))
            orig = np.empty(len(obj.data.vertices) * 3)
            obj.data.attributes[ORIG_ATTR].data.foreach_get("vector", orig)
            orig = orig.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
            evaluated = obj.evaluated_get(depsgraph)
            new = np.empty(len(evaluated.data.vertices) * 3)
            evaluated.data.vertices.foreach_get("co", new)
            new = new.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
            changed = np.linalg.norm(new - orig, axis=1) > 1e-6
            if changed.any():
                fname = f"{obj['ap_mesh_name']}.npz"
                np.savez_compressed(
                    os.path.join(out, fname), orig=to_game(orig[changed]), new=to_game(new[changed])
                )
                edits.append(
                    {**entry, "action": "shape", "file": fname, "changed": int(changed.sum())}
                )
            columns, names = [], []
            for _, _, group in zone_groups:
                z = read_attr(obj, f"apjw_{group}")
                if z is not None:
                    columns.append(z)
                    names.append(group)
            weights = np.stack(columns, axis=1) if columns else np.zeros((0, 0))
            used = weights.max(axis=1) > 0 if columns else np.zeros(0, dtype=bool)
            if used.any():
                fname = f"{obj['ap_mesh_name']}_jiggle.npz"
                np.savez_compressed(
                    os.path.join(out, fname),
                    orig=to_game(orig[used]),
                    weights=weights[used],
                    groups=np.array(names),
                )
                edits.append({**entry, "action": "skin", "file": fname, "changed": int(used.sum())})
    finally:
        arm.data.pose_position = old_pose
        for m in masks:
            m.show_viewport = True
    jiggle = []
    for zone, side, group in zone_groups:
        for bone in zone_bones(arm, group):
            head = model_matrix(arm) @ bone.head_local
            jiggle.append(
                {
                    "zone": zone,
                    "side": side,
                    "group": group,
                    "bone": bone.name,
                    "parent": bone.parent.name,
                    "head": to_game(np.array(head))[0].tolist(),
                    "amount": getattr(scene, f"ap_ja_{zone}"),
                }
            )
    capabilities = model_capabilities()
    physics = {}
    chest = {k: getattr(scene, f"ap_phys_chest_{k}") for k in CHEST_KEYS}
    if capabilities["native_chest"] and any(
        abs(v - GAME_CHEST[k]) > 1e-6 for k, v in chest.items()
    ):
        physics["chest"] = game_physics(scene, "chest", CHEST_KEYS)
    for zone in ZONES:
        if any(z == zone for z, _, _ in zone_groups):
            physics[zone] = game_physics(scene, zone)
            physics[zone]["limitAxis"] = getattr(scene, f"ap_phys_{zone}_axis").lower()
    manifest = {
        "format": 4,
        "name": name,
        "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "source_blend": source_blend or bpy.data.filepath,
        "parts": sorted(parts),
        # meshes still in the scene per part: the builder removes the others (deleted here)
        "present_meshes": {
            part: sorted(o["ap_mesh_name"] for o in game_meshes() if o["ap_part"] == part and not o.get("ap_body_repair"))
            for part in sorted(parts)
        },
        "sliders": shape_engine.export_sliders({k: getattr(scene, f"ap_{k}") for k in SLIDERS}, SLIDERS),
        "edits": edits,
        "jiggle": jiggle,
        "physics": physics,
    }
    if body_repairs:
        manifest["body_repairs"] = body_repairs
    if scene.get("ap_shape_engine_revision", 0) >= SHAPE_ENGINE_REVISION and any(
        abs(getattr(scene, f"ap_{k}") - spec[1]) > shape_engine.DEFAULT_TOLERANCE for k, spec in SLIDERS.items()
    ):
        # Studio 1.3 would reshape this edit on open (rollback checks this marker). Edits
        # whose shape is revision 2 throughout carry no marker and keep their build inputs.
        manifest["shape_engine"] = SHAPE_ENGINE_REVISION
    torso = torso_api().preset(scene)
    if torso is not None:
        manifest["shal_torso"] = torso
    height = height_manifest(scene)
    if height is not None:
        manifest["character_height"] = height
    if capabilities["skirt"] and abs(scene.ap_skirt_length - 1.0) > 1e-6:
        manifest["skirt_length"] = scene.ap_skirt_length
    for keyword in ("skirt", "tail"):
        if capabilities[keyword] and getattr(scene, f"ap_remove_{keyword}"):
            manifest[f"remove_{keyword}"] = True
    with open(os.path.join(out, "mod.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    if staged:
        return out, manifest
    old = final + ".old"
    if os.path.isdir(old):
        shutil.rmtree(old)
    if os.path.isdir(final):
        os.replace(final, old)
    os.replace(out, final)
    shutil.rmtree(old, ignore_errors=True)
    return final, manifest


# =========================================================================== presets
def preset_folder(scene):
    """Where presets live: the panel's folder, else <workspace>/presets next to the
    character library, else a presets folder beside this .blend."""
    if scene.ap_preset_dir:
        return bpy.path.abspath(scene.ap_preset_dir)
    here = bpy.path.abspath("//") or os.getcwd()
    parts = os.path.normpath(here).split(os.sep)
    if "workspace" in parts:
        return os.sep.join(parts[: parts.index("workspace") + 1] + ["presets"])
    return os.path.join(here, "presets")


def preset_data(scene):
    """Everything a preset carries: shape sliders, jiggle zones, physics per part."""
    return {
        "format": 1,
        "height": float(scene.ap_height),
        "proportions": exported_proportions(proportion_values(scene)),
        "shal_torso": torso_api().preset(scene),
        "body_repair": body_repair_api().preset(scene),
        "shape_engine": SHAPE_ENGINE_REVISION,
        "legacy": sorted(legacy_parts(scene)),
        "sliders": {k: getattr(scene, f"ap_{k}") for k in SLIDERS},
        "zones": {
            z: {"on": getattr(scene, f"ap_jz_{z}"), "amount": getattr(scene, f"ap_ja_{z}")}
            for z in ZONES
        },
        "physics": {
            p: {
                **{k: getattr(scene, f"ap_phys_{p}_{k}") for k in PHYSICS},
                "axis": getattr(scene, f"ap_phys_{p}_axis"),
            }
            for p in PHYSICS_PARTS
        },
    }


def apply_preset_data(scene, data):
    """Set every value of a preset on this character and rebuild shape and zones."""
    # Every control the preset does not carry goes back to its neutral default (an older
    # preset has no expanded or shape engine 3 controls), instead of inheriting the
    # previous look. Renamed and out-of-range values migrate (shape_engine.migrate_sliders)
    # and every adjustment is returned, so the caller can report it.
    # everything is checked before the scene changes: a damaged preset changes nothing
    if not isinstance(data, dict) or not isinstance(data.get("sliders", {}), dict):
        raise ValueError("This preset file is damaged (no slider values)")
    legacy = shape_engine.preset_legacy(data)
    values, notes = shape_engine.migrate_sliders(data.get("sliders", {}), SLIDERS, LIMITS)
    values = {**{key: spec[1] for key, spec in SLIDERS.items()}, **values}
    set_proportion_values(scene, data.get("proportions", {}))
    scene.ap_height = float(data.get("height", scene.get("ap_height_native", 1.7)))
    scene.ap_chest_large = values["chest_size"] > CHEST_MAX + 1e-6  # made with Larger sizes
    set_slider_values(scene, values, update=False)
    set_legacy(scene, legacy)
    torso_api().apply_preset(scene, data)
    body_repair_api().apply_preset(scene, data)
    for part, values in data.get("physics", {}).items():
        if part not in PHYSICS_PARTS:
            continue
        for key, value in values.items():
            if key == "axis" and value in LIMIT_AXES:
                setattr(scene, f"ap_phys_{part}_axis", value)
            elif key in PHYSICS:
                setattr(scene, f"ap_phys_{part}_{key}", value)
    zones = data.get("zones", {})
    for zone in ZONES:  # switch zones first, so amount changes rebuild only active ones
        want = bool(zones.get(zone, {}).get("on", False))
        if not want and getattr(scene, f"ap_jz_{zone}"):
            remove_zone(zone)
            setattr(scene, f"ap_jz_{zone}", False)
    for zone in ZONES:
        cfg = zones.get(zone, {})
        if "amount" in cfg:
            setattr(scene, f"ap_ja_{zone}", cfg["amount"])
        if cfg.get("on"):
            setattr(scene, f"ap_jz_{zone}", True)
            apply_zone(zone)
    recompute()
    return notes


def save_preset(scene, name):
    folder = preset_folder(scene)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{bpy.path.clean_name(name)}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(preset_data(scene), fh, indent=2)
    return path


def load_preset(scene, path):
    """Apply a preset file; returns the notes on values that had to be adjusted."""
    with open(path, encoding="utf-8") as fh:
        return apply_preset_data(scene, json.load(fh))


_preset_items: list = []


def _preset_enum(self, context):
    _preset_items.clear()
    folder = preset_folder(context.scene) if context and context.scene else ""
    for path in preset_store.list_presets(folder) if folder else []:
        name = os.path.splitext(os.path.basename(path))[0]
        _preset_items.append((path, name, path))
    if not _preset_items:
        _preset_items.append(("", "(no presets yet)", "Save one first"))
    return _preset_items


# =========================================================================== operators
class AP_OT_preset_save(bpy.types.Operator):
    bl_idname = "ap.preset_save"
    bl_label = "Save preset"
    bl_description = "Save the body sliders, skirt length, jiggle zones and physics as a preset"

    def execute(self, context):
        name = context.scene.ap_preset_name.strip()
        if not name:
            self.report({"ERROR"}, "Type a preset name first")
            return {"CANCELLED"}
        path = save_preset(context.scene, name)
        self.report({"INFO"}, f"Saved preset {path}")
        return {"FINISHED"}


class AP_OT_preset_apply(bpy.types.Operator):
    bl_idname = "ap.preset_apply"
    bl_label = "Apply preset"
    bl_description = "Set this character to the chosen preset (shape, skirt, jiggle, physics)"

    def execute(self, context):
        scene = context.scene
        path = scene.ap_preset
        if not path or not os.path.exists(path):
            self.report({"ERROR"}, "Choose a preset first")
            return {"CANCELLED"}
        if not scene.ap_ready:
            bpy.ops.ap.setup_shaping()
        migrate_zones()
        try:
            notes = load_preset(scene, path)
        except (ValueError, OSError) as exc:
            self.report({"ERROR"}, f"Preset not applied: {exc}")
            return {"CANCELLED"}
        if notes:  # renamed, limited or unknown values: never adjusted silently
            for note in notes:
                print(f"AP preset {os.path.basename(path)}: {note}")
            self.report({"WARNING"}, f"Applied preset {os.path.basename(path)}; adjusted: " + "; ".join(notes))
        else:
            self.report({"INFO"}, f"Applied preset {os.path.basename(path)}")
        return {"FINISHED"}


class AP_OT_preset_delete(bpy.types.Operator):
    bl_idname = "ap.preset_delete"
    bl_label = "Delete preset"
    bl_description = (
        "Delete the chosen saved preset (it moves to the presets folder's .deleted folder, "
        "so it can be restored). The character and its sliders do not change"
    )
    # The file named in the confirmation, captured when it opens: the preset list is positional,
    # so another editor deleting a preset meanwhile must not make Delete hit a different file.
    path: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    identity: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        scene = context.scene
        if not scene or not scene.ap_preset:
            cls.poll_message_set("Choose a saved preset first")
            return False
        reason = preset_store.protection(preset_folder(scene), scene.ap_preset)
        if reason:
            cls.poll_message_set(reason)
        return not reason

    def invoke(self, context, event):
        self.path = context.scene.ap_preset
        self.identity = preset_store.identity(self.path)
        name = preset_store.preset_name(self.path)
        return context.window_manager.invoke_confirm(
            self, event, title="Delete preset",
            message=f'Delete the preset "{name}"? The character does not change.',
            confirm_text="Delete", icon="WARNING",
        )

    def execute(self, context):
        scene = context.scene
        folder = preset_folder(scene)
        path = self.path or scene.ap_preset
        before = preset_store.list_presets(folder)
        try:
            moved = preset_store.delete_preset(folder, path, expect=self.identity or None)
        except OSError as exc:  # PermissionError included: protected or not writable
            self.report({"ERROR"}, f"Preset not deleted: {exc}")
            return {"CANCELLED"}
        after = preset_store.list_presets(folder)
        _preset_enum(None, context)  # refresh the list now
        target = preset_store.selection_after(before, path, after)
        # With no preset left the list holds only the "(no presets yet)" placeholder, which
        # Blender cannot select (an empty identifier); the selection then reads as empty.
        if target:
            scene.ap_preset = target
        print(f"AP preset deleted: {path} -> {moved}")
        self.report({"INFO"}, f"Deleted preset {preset_store.preset_name(path)} (kept in {preset_store.TRASH})")
        return {"FINISHED"}


class AP_OT_setup(bpy.types.Operator):
    bl_idname = "ap.setup_shaping"
    bl_label = "Start shaping"
    bl_description = "Prepare the character for the body sliders"

    def execute(self, context):
        global _capabilities
        if skeleton() is None or not shaped_meshes():
            self.report({"ERROR"}, "Open an exported character first")
            return {"CANCELLED"}
        for obj in list(bpy.data.objects):  # remove bubbles from version 0.1
            if "ap_region" in obj:
                bpy.data.objects.remove(obj, do_unlink=True)
        for obj in shaped_meshes():
            ensure_keys(obj)
        _cache.clear()
        _capabilities = None
        remember_meshes(context.scene)
        prepare_height(context.scene)
        migrate_zones()
        # a character set up now is shaped by shape engine 3, with Studio's original belly
        context.scene["ap_shape_engine_revision"] = SHAPE_ENGINE_REVISION
        set_legacy(context.scene, shape_engine.with_restored(()))
        context.scene.ap_ready = True
        recompute()
        if not model_capabilities()["native_chest"] and context.scene.ap_phys_part == "chest":
            context.scene.ap_phys_part = "butt"
        return {"FINISHED"}


# Belly controls that shape a belly mass. They have no mass to shape while belly Size is 1
# (upstream 0.9.17's design, as in 1.3): GROWN ones only above 1, SIZED ones above or below 1
# (a smaller belly uses its height, width and sag too). Roll works at any size; Width and
# Height also place the roll.
BELLY_GROWN = ("belly_soft", "belly_apron", "belly_crease", "belly_navel", "belly_hipline")
BELLY_SIZED = ("belly_sag", "belly_width", "belly_height")


def slider_active(scene, key):
    """Whether a control currently changes the shape (inactive ones stay editable, greyed)."""
    size = float(getattr(scene, "ap_belly", 1.0))
    if key in BELLY_GROWN:
        return size > 1.0 + 1e-6
    if key in BELLY_SIZED:
        rolls = key != "belly_sag" and float(getattr(scene, "ap_belly_fold", 0.0)) > 0
        return abs(size - 1.0) > 1e-6 or rolls
    if key == "belly_fold_height":
        return float(getattr(scene, "ap_belly_fold", 0.0)) > 0
    if key in ("chest_shape", "chest_round"):  # they shape breast growth (grow_mound)
        return (abs(float(scene.ap_chest_size) - 1.0) > 1e-6 or abs(float(scene.ap_chest_lift)) > 1e-6
                or abs(float(scene.ap_chest_soft) - 0.5) > 1e-6)
    return True


def draw_belly_hint(layout, scene):
    parts = shape_engine.parse_legacy(scene.get(LEGACY_KEY))
    if parts is not None and "belly" not in parts:
        # an edit made with the 0.9.17 belly (1.4 to 0.1.0-alpha.1) keeps it until a belly
        # control moves (Batch D correction); nothing changes by opening or other sliders
        layout.label(text="This edit's belly has the 1.4 shape.", icon="INFO")
        layout.label(text="Moving a belly control switches it to the original belly (Ctrl+Z undoes).")
    elif abs(float(getattr(scene, "ap_belly", 1.0)) - 1.0) <= 1e-6:
        layout.label(text="Height, Width and Sag shape a changed Size", icon="INFO")
        layout.label(text="(Fold height and Width also shape the Fat fold)")


def draw_slider(layout, scene, key, reset=True):
    """One shape slider with its own reset button; chest Size gets the Larger toggle beside
    it (with it on, the slider goes beyond 2.2). A control that cannot change the shape yet
    (see slider_active) is greyed but stays editable."""
    row = layout.row(align=True)
    row.active = slider_active(scene, key)
    if key != "chest_size":
        row.prop(scene, f"ap_{key}", text=SLIDERS[key][0], slider=True)
    else:
        prop = "ap_chest_size_large" if scene.ap_chest_large else "ap_chest_size"
        row.prop(scene, prop, text=SLIDERS[key][0], slider=True)
        row.prop(scene, "ap_chest_large", text="Larger", toggle=True)
    if reset:
        sub = row.row(align=True)
        sub.enabled = abs(getattr(scene, f"ap_{key}") - SLIDERS[key][1]) > 1e-6
        sub.operator("ap.reset_slider", text="", icon="LOOP_BACK").key = key


def draw_engine_notice(layout, scene):
    """Tell the user which parts keep their shape from before 1.4, with the way out."""
    parts = shape_engine.parse_legacy(scene.get(LEGACY_KEY)) or set()
    if "chest" not in parts:  # (the belly is Studio's original shape by design)
        return
    box = layout.box()
    box.label(text="Kept from before Studio 1.4: chest shape", icon="INFO")
    box.label(text="Moving a breast slider switches it to the new shapes")
    box.operator("ap.shape_engine_upgrade", icon="FILE_REFRESH")


class AP_OT_reset(bpy.types.Operator):
    bl_idname = "ap.reset_sliders"
    bl_label = "Reset shape"
    bl_description = "Set every body shape control back to the original body (height, proportions, clothes, jiggle and presets stay)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        scene = context.scene
        torso_api().set_values(scene, refresh=False)
        scene.ap_chest_large = False
        set_legacy(scene, shape_engine.with_restored(()))  # neutral values: new shapes, original belly
        # the body only: skirt length and the outfit toggles stay (they have their own resets)
        set_slider_values(scene, {key: spec[1] for key, spec in SLIDERS.items() if spec[4] != "Clothes"})
        return {"FINISHED"}


class AP_OT_reset_group(bpy.types.Operator):
    bl_idname = "ap.reset_shape_group"
    bl_label = "Reset section"
    bl_description = "Restore only this section's shape controls to their neutral values"
    bl_options = {"REGISTER", "UNDO"}

    group: bpy.props.StringProperty()

    def execute(self, context):
        if self.group not in GROUPS:
            self.report({"ERROR"}, "Unknown shape section")
            return {"CANCELLED"}
        keys = [key for key, spec in SLIDERS.items() if spec[4] == self.group]
        if "chest_size" in keys:
            context.scene.ap_chest_large = False
        note_slider_change(context.scene, keys)
        set_slider_values(context.scene, {key: SLIDERS[key][1] for key in keys})
        return {"FINISHED"}


class AP_OT_reset_slider(bpy.types.Operator):
    bl_idname = "ap.reset_slider"
    bl_label = "Reset"
    bl_description = "Set this control back to its neutral value"
    bl_options = {"REGISTER", "UNDO"}

    key: bpy.props.StringProperty()

    def execute(self, context):
        if self.key not in SLIDERS:
            self.report({"ERROR"}, "Unknown shape control")
            return {"CANCELLED"}
        if self.key == "chest_size":
            context.scene.ap_chest_large = False
        setattr(context.scene, f"ap_{self.key}", SLIDERS[self.key][1])  # a user change
        return {"FINISHED"}


class AP_OT_shape_engine_upgrade(bpy.types.Operator):
    bl_idname = "ap.shape_engine_upgrade"
    bl_label = "Use the new shapes"
    bl_description = (
        "Reshape the chest (and layered clothes) this edit kept from before Studio 1.4 with "
        "shape engine 3, using the same slider values. The belly keeps Studio's original shape. "
        "Ctrl+Z undoes it"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        # the chest (and layering) only: the belly stays as it is (restored or, in an edit
        # made with 0.9.17's belly, that belly until one of its controls moves)
        kept = shape_engine.parse_legacy(context.scene.get(LEGACY_KEY)) or set()
        set_legacy(context.scene, {p for p in kept if p in shape_engine.RESTORED_PARTS})
        recompute()
        return {"FINISHED"}
        return {"FINISHED"}


class AP_OT_jiggle_toggle(bpy.types.Operator):
    bl_idname = "ap.jiggle_toggle"
    bl_label = "Toggle jiggle zone"
    bl_description = "Add or remove a jiggle bone (with automatic weights) for this zone"
    zone: bpy.props.StringProperty()

    def execute(self, context):
        scene = context.scene
        remember_meshes(scene)
        migrate_zones()
        prop = f"ap_jz_{self.zone}"
        if getattr(scene, prop):
            remove_zone(self.zone)
            setattr(scene, prop, False)
            self.report({"INFO"}, f"Removed {ZONES[self.zone][0]} jiggle")
        else:
            setattr(scene, prop, True)
            count = apply_zone(self.zone)
            self.report({"INFO"}, f"{ZONES[self.zone][0]} jiggle: {count} vertices weighted")
        return {"FINISHED"}


class AP_OT_physics_default(bpy.types.Operator):
    bl_idname = "ap.physics_default"
    bl_label = "Default"
    bl_description = "Default settings for this part (for the chest: the game's own)"

    def execute(self, context):
        part = context.scene.ap_phys_part
        for key, value in PART_DEFAULTS[part].items():
            setattr(context.scene, f"ap_phys_{part}_{key}", value)
        setattr(context.scene, f"ap_phys_{part}_axis", PART_AXIS[part])
        return {"FINISHED"}


class AP_OT_physics_strong(bpy.types.Operator):
    bl_idname = "ap.physics_strong"
    bl_label = "Strong test"
    bl_description = "Very visible jiggle for this part, to check in the game that it moves"

    def execute(self, context):
        part = context.scene.ap_phys_part
        for key, value in STRONG_TEST.items():
            setattr(context.scene, f"ap_phys_{part}_{key}", value)
        return {"FINISHED"}


class AP_OT_load_motions(bpy.types.Operator):
    bl_idname = "ap.load_motions"
    bl_label = "Load game motions"
    bl_description = "Load motion files exported with `apmod motions` (folder of .npz files)"

    def execute(self, context):
        folder = bpy.path.abspath(context.scene.ap_motion_dir)
        count = load_motions(folder)
        self.report({"INFO"}, f"Loaded {count} motions from {folder}")
        return {"FINISHED"}


class AP_OT_preview(bpy.types.Operator):
    bl_idname = "ap.preview_motion"
    bl_label = "Preview"
    bl_description = "Simulate the jiggle on the chosen motion and play it"

    def execute(self, context):
        scene = context.scene
        autoload_motions()
        migrate_zones()
        key = scene.ap_motion
        if key not in TEST_MOTIONS and key not in _motions:
            self.report({"ERROR"}, "Load game motions first")
            return {"CANCELLED"}
        arm = skeleton()
        try:
            frames = bake_preview(arm, scene, key)
        except (ValueError, np.linalg.LinAlgError) as exc:
            stop_preview(arm)
            self.report({"ERROR"}, f"Motion cannot be previewed safely: {exc}")
            return {"CANCELLED"}
        if not bpy.app.background and context.screen and not context.screen.is_animation_playing:
            bpy.ops.screen.animation_play()
        self.report({"INFO"}, f"Previewing {frames} frames")
        return {"FINISHED"}


class AP_OT_stop(bpy.types.Operator):
    bl_idname = "ap.stop_preview"
    bl_label = "Stop"
    bl_description = "Stop the preview and return to the rest pose"

    def execute(self, context):
        if not bpy.app.background and context.screen and context.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        stop_preview(skeleton())
        context.scene.frame_set(1)
        return {"FINISHED"}


class AP_OT_export(bpy.types.Operator):
    bl_idname = "ap.export_mod"
    bl_label = "Export mod"
    bl_description = "Write shape changes, removed parts and jiggle zones as a mod folder"

    def execute(self, context):
        scene = context.scene
        root = bpy.path.abspath(scene.ap_mod_dir)
        name = bpy.path.clean_name(scene.ap_mod_name) or "my_mod"
        out, manifest = export_mod(name, root)
        counts = {a: sum(e["action"] == a for e in manifest["edits"]) for a in ("shape", "remove")}
        self.report(
            {"INFO"},
            f"Exported {counts['shape']} reshaped, {counts['remove']} removed meshes and "
            f"{len(manifest['jiggle'])} jiggle bones to {out}",
        )
        return {"FINISHED"}


class AP_PT_panel(bpy.types.Panel):
    bl_label = "AP Mod Tools"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "AP Mod"

    def draw(self, context):
        scene = context.scene
        layout = self.layout
        if not game_meshes():
            layout.label(text="Open an exported character .blend")
            return
        if not scene.ap_ready:
            layout.operator("ap.setup_shaping", icon="PLAY")
            return
        capabilities = model_capabilities()
        box = layout.box()
        box.label(text="Presets", icon="PRESET")
        row = box.row(align=True)
        row.prop(scene, "ap_preset", text="")
        row.operator("ap.preset_apply", text="Apply", icon="CHECKMARK")
        row.operator("ap.preset_delete", text="", icon="TRASH")
        row = box.row(align=True)
        row.prop(scene, "ap_preset_name", text="")
        row.operator("ap.preset_save", text="Save", icon="FILE_TICK")
        draw_engine_notice(layout, scene)
        box = layout.box()
        box.label(text="Character height")
        draw_height_controls(box, scene)
        box = layout.box()
        box.label(text="Proportion correction")
        draw_proportion_controls(box, scene)
        for group in GROUPS:
            box = layout.box()
            box.label(text=group, icon="MOD_SMOOTH")
            if group == "Breasts" and not capabilities["chest_shape"]:
                box.label(text="Chest shaping is unavailable for this outfit", icon="INFO")
                continue
            for key, spec in SLIDERS.items():
                if spec[4] == group and key not in HIDDEN_SLIDERS and (group != "Clothes" or capabilities["skirt"]):
                    draw_slider(box, scene, key)
            if group == "Clothes":
                if capabilities["skirt"]:
                    box.prop(scene, "ap_remove_skirt", text="Remove skirt in game")
                else:
                    box.label(text="This outfit has no skirt controls", icon="INFO")
                if capabilities["tail"]:
                    box.prop(scene, "ap_remove_tail", text="Remove tail in game")
                if not capabilities["clothes"]:
                    box.label(text="No removable skirt or tail was found", icon="INFO")
                body_repair_api().draw_controls(box, scene)
        box = layout.box()
        box.label(text="Torso morphs")
        torso_api().draw_controls(box, scene)
        layout.operator("ap.reset_sliders", icon="LOOP_BACK")

        box = layout.box()
        box.label(text="Jiggle zones", icon="FORCE_HARMONIC")
        if capabilities["native_chest"]:
            box.label(text="Chest physics: built into the game", icon="CHECKMARK")
        else:
            box.label(text="This outfit has no native chest physics", icon="INFO")
        for zone, (label, _, _) in ZONES.items():
            on = getattr(scene, f"ap_jz_{zone}")
            row = box.row(align=True)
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
        sub = box.box()
        sub.label(text="Physics (each part has its own)")
        sub.row().prop(scene, "ap_phys_part", expand=True)
        part = scene.ap_phys_part
        supported_physics = part != "chest" or capabilities["native_chest"]
        controls = sub.column()
        controls.enabled = supported_physics
        for key, spec in PHYSICS.items():
            if part == "chest" and key in ("limit", "reach"):
                continue
            if key == "bounce" and part != "thighs":
                continue
            if key == "limit":
                controls.prop(scene, f"ap_phys_{part}_axis", text="Limit")
                controls.prop(scene, f"ap_phys_{part}_limit", text="Allowed", slider=True)
                continue
            controls.prop(scene, f"ap_phys_{part}_{key}", text=spec[0], slider=True)
        if part == "chest" and not supported_physics:
            sub.label(text="Chest physics is unavailable on this rig", icon="INFO")
        elif part == "chest":
            sub.label(text="Chest settings also move the ears", icon="INFO")
        elif not getattr(scene, f"ap_jz_{part}"):
            sub.label(text=f"{part.capitalize()} jiggle is off", icon="INFO")
        elif part == "bust":
            sub.label(text="Adds to the game's own chest physics", icon="INFO")
        if supported_physics:
            feel = spring_feel(
                getattr(scene, f"ap_phys_{part}_spring"),
                getattr(scene, f"ap_phys_{part}_damping"),
            )
            sub.label(text=feel, icon="FORCE_HARMONIC")
        row = sub.row(align=True)
        row.enabled = supported_physics
        row.operator("ap.physics_default", icon="LOOP_BACK")
        row.operator("ap.physics_strong", icon="FORCE_HARMONIC")

        box = layout.box()
        box.label(text="Motion preview", icon="PLAY")
        row = box.row(align=True)
        row.prop(scene, "ap_motion_dir", text="")
        row.operator("ap.load_motions", text="Load", icon="IMPORT")
        if not _motions:
            box.label(text="No game motions loaded: run `apmod motions <id>`", icon="INFO")
        box.prop(scene, "ap_motion", text="")
        box.prop(scene, "ap_preview_speed", slider=True)
        row = box.row(align=True)
        row.operator("ap.preview_motion", icon="PLAY")
        row.operator("ap.stop_preview", icon="PAUSE")

        box = layout.box()
        box.label(text="Parts (untick to remove)", icon="OUTLINER_OB_MESH")
        for obj in sorted(game_meshes(), key=lambda o: o.name):
            if not obj.get("ap_body_repair"):
                box.prop(obj, "ap_keep", text=obj["ap_mesh_name"])
        box = layout.box()
        box.label(text="Export", icon="EXPORT")
        box.prop(scene, "ap_mod_name", text="Name")
        box.prop(scene, "ap_mod_dir", text="Folder")
        box.operator("ap.export_mod", icon="CHECKMARK")


CLASSES = (
    AP_OT_height_preset,
    AP_OT_reset_proportions,
    AP_OT_reset_proportion,
    AP_OT_reset_height,
    AP_OT_reset_rig,
    AP_OT_preset_save,
    AP_OT_preset_apply,
    AP_OT_preset_delete,
    AP_OT_setup,
    AP_OT_reset,
    AP_OT_reset_group,
    AP_OT_reset_slider,
    AP_OT_shape_engine_upgrade,
    AP_OT_jiggle_toggle,
    AP_OT_physics_default,
    AP_OT_physics_strong,
    AP_OT_load_motions,
    AP_OT_preview,
    AP_OT_stop,
    AP_OT_export,
    AP_PT_panel,
)


def register():
    S = bpy.types.Scene
    lo, hi = height_limits()
    S.ap_height = bpy.props.FloatProperty(
        name="Character height", description="Whole-character visual height in client units; includes outfit and headgear",
        min=lo, max=hi, precision=3, get=_height_get, set=_height_set,
    )
    for key, (label, lo, hi, desc) in PROPORTIONS.items():
        setattr(S, f"ap_prop_{key}", bpy.props.FloatProperty(
            name=label, description=desc, default=1.0, min=lo, max=hi, precision=3,
            update=_proportion_update,
        ))
    for key, (label, default, lo, hi, _, desc) in SLIDERS.items():
        hard_lo, hard_hi = LIMITS.get(key, (lo, hi))
        setattr(
            S,
            f"ap_{key}",
            bpy.props.FloatProperty(
                name=label,
                description=desc,
                default=default,
                min=hard_lo,
                max=hard_hi,
                soft_min=lo,
                soft_max=hi,
                update=_chest_size_update if key == "chest_size" else _slider_updater(key),
            ),
        )
    S.ap_chest_large = bpy.props.BoolProperty(
        name="Larger sizes",
        description="Chest sizes above 2.2: the slider then goes up to 4 (type up to 6)",
        default=False,
        update=_chest_large_update,
    )
    S.ap_chest_size_large = bpy.props.FloatProperty(  # the same value, a longer slider
        name="Size",
        description="Breast volume. 1: the game's size. Type a value for more than 4",
        min=LIMITS["chest_size"][0],
        max=LIMITS["chest_size"][1],
        soft_min=SLIDERS["chest_size"][2],
        soft_max=4.0,
        get=_get_chest_size,
        set=_set_chest_size,
    )
    for zone, (label, _, _) in ZONES.items():
        setattr(S, f"ap_jz_{zone}", bpy.props.BoolProperty(default=False))
        setattr(
            S,
            f"ap_ja_{zone}",
            bpy.props.FloatProperty(
                name=f"{label} amount",
                description="How much of the flesh follows the jiggle bone",
                default=0.7,
                min=0.1,
                max=1.0,
                update=_amount_update,
            ),
        )
    for part in PHYSICS_PARTS:
        for key, (label, lo, hi, _, desc) in PHYSICS.items():
            setattr(
                S,
                f"ap_phys_{part}_{key}",
                bpy.props.FloatProperty(
                    name=label,
                    description=desc,
                    default=PART_DEFAULTS[part][key],
                    min=lo,
                    max=hi,
                    update=_reach_update if key in ("reach", "bounce") else None,
                ),
            )
    axes = [(key, label, desc) for key, (_, label, desc) in LIMIT_AXES.items()]
    for part in PHYSICS_PARTS:
        setattr(
            S,
            f"ap_phys_{part}_axis",
            bpy.props.EnumProperty(name="Limit", items=axes, default=PART_AXIS[part]),
        )
    S.ap_preset = bpy.props.EnumProperty(name="Preset", items=_preset_enum)
    S.ap_preset_name = bpy.props.StringProperty(name="Preset name", default="my_preset")
    S.ap_preset_dir = bpy.props.StringProperty(
        name="Preset folder",
        description="Empty: <workspace>/presets next to the character library",
        default="",
        subtype="DIR_PATH",
    )
    S.ap_remove_skirt = bpy.props.BoolProperty(
        name="Remove skirt in game",
        description="Take the skirt off this outfit in the game (decorative skirts)",
        default=False,
        update=_hide_skirt_update,
    )
    S.ap_remove_tail = bpy.props.BoolProperty(
        name="Remove tail in game",
        description="Take the tail off in the game, also when it is part of the outfit mesh",
        default=False,
        update=_hide_skirt_update,
    )
    S.ap_hide_skirt = bpy.props.BoolProperty(
        name="Hide skirt",
        description="Hide the skirt in Blender to see the body move (not exported)",
        default=False,
        update=_hide_skirt_update,
    )
    S.ap_phys_part = bpy.props.EnumProperty(
        name="Part",
        # explicit numbers: Blender stores the number, and 1.3 saved chest 0, butt 1,
        # belly 2, thighs 3; Bust (new in 1.4) must not shift them
        items=[(p, p.capitalize(), f"Physics settings for the {p}", PHYSICS_PART_NUMBERS[p])
               for p in PHYSICS_PARTS],
    )
    S.ap_preview_speed = bpy.props.FloatProperty(
        name="Speed",
        description="Preview playback speed. The physics is computed at game speed and shown "
        "in slow motion",
        default=1.0,
        min=0.1,
        max=1.0,
    )
    S.ap_ready = bpy.props.BoolProperty(default=False)
    S.ap_mod_name = bpy.props.StringProperty(default="my_mod")
    S.ap_mod_dir = bpy.props.StringProperty(default="//../mods", subtype="DIR_PATH")
    S.ap_motion_dir = bpy.props.StringProperty(default="//motions", subtype="DIR_PATH")
    S.ap_motion = bpy.props.EnumProperty(name="Motion", items=_motion_enum)
    bpy.types.Object.ap_keep = bpy.props.BoolProperty(default=True, update=_keep_update)
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    torso_api().register(sys.modules[__name__])
    body_repair_api().register(sys.modules[__name__])
    bpy.app.handlers.load_post.append(_on_file_loaded)
    bpy.app.timers.register(_autoload_soon, first_interval=0.5)  # file already open


def unregister():
    body_repair_api().unregister()
    torso_api().unregister()
    if _on_file_loaded in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_file_loaded)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    S = bpy.types.Scene
    delattr(S, "ap_height")
    for key in PROPORTIONS:
        delattr(S, f"ap_prop_{key}")
    for key in SLIDERS:
        delattr(S, f"ap_{key}")
    delattr(S, "ap_chest_size_large")
    delattr(S, "ap_chest_large")
    for zone in ZONES:
        delattr(S, f"ap_jz_{zone}")
        delattr(S, f"ap_ja_{zone}")
    for part in PHYSICS_PARTS:
        for key in PHYSICS:
            delattr(S, f"ap_phys_{part}_{key}")
        delattr(S, f"ap_phys_{part}_axis")
    delattr(S, "ap_hide_skirt")
    delattr(S, "ap_remove_skirt")
    delattr(S, "ap_remove_tail")
    for prop in ("ap_preset", "ap_preset_name", "ap_preset_dir"):
        delattr(S, prop)
    for prop in (
        "ap_phys_part",
        "ap_preview_speed",
        "ap_ready",
        "ap_mod_name",
        "ap_mod_dir",
        "ap_motion_dir",
        "ap_motion",
    ):
        delattr(S, prop)
    del bpy.types.Object.ap_keep
