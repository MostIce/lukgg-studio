"""Apply an exported mod (mod.json + npz files from the Blender add-on) to the client's
assets and stage patched pack files plus the updated catalog, ready to install.

Edits are relative to the original data, so a mod contains no game meshes:
- "shape":  new positions for changed vertices of the lod0 mesh the creator edited. Every
            detail level of the part gets the same deformation, transferred by inverse-
            distance blending of the nearest lod0 vertices. Normals/tangents are rotated
            with the surface, bounds are recomputed.
- "remove": the mesh keeps its data but every triangle collapses, so nothing is drawn.
- "skin":   jiggle zones. Format 4 ("groups" in the npz): every zone side has one jiggle
            bone per carrying body bone (its child, same motion when nothing jiggles); a
            vertex hands the share z of its strongest carrier's weight to that bone's
            jiggle child, so without jiggle the game's own skinning is unchanged. Older
            mods ("bones" in the npz): the zone bone takes weight from all bones.
- "skirt_length": skirt chains (bones named *Skirt* under another skirt bone) are scaled
            from their first bone. Part-bone and cloth-physics rest positions change;
            original bind poses stay fixed so skinning visibly follows the changed chain.

Physics (MagicaCloth2 BoneSpring, the system the game uses for the chest): every jiggle zone
(bust, butt, belly, thighs) gets its own BoneSpring component, cloned from the outfit's chest
component, so each zone has its own settings. "physics" in mod.json (format 3) holds one
settings block per group: "chest" (the game's own component, which also moves the ears)
and one per zone. Format 2 mods have a single block: the zones are then added to the
chest component and share its settings.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ap_modding.assets import AssetLoader, Obj
from ap_modding.catalog import current_manifest
from ap_modding.characters import supports_body_type
from ap_modding.character_height import apply_height, validate_height
from ap_modding.export_gltf import euler_to_quat, quat_matrix
from ap_modding.installer import original_path

LOD_SUFFIXES = ("lod0", "lod1", "lod2", "lod3", "lod4", "lod5", "extra", "extramobile")


def part_stem(path):
    """Dorm outfits can ship only an extra mesh instead of a lod0 mesh."""
    stem=re.sub(r'_(?:lod[0-5]|extra|extramobile)\.asset$','',path)
    if stem==path:raise ValueError('Unsupported character part detail suffix: '+path)
    return stem
FORMAT_SIZE = {0: 4, 1: 2, 2: 1, 3: 1, 4: 2, 5: 2, 6: 1, 7: 1, 8: 2, 9: 2, 10: 4, 11: 4}
FORMAT_DTYPE = {
    0: np.float32,
    1: np.float16,
    2: np.uint8,
    3: np.int8,
    4: np.uint16,
    5: np.int16,
    6: np.uint8,
    7: np.int8,
    8: np.uint16,
    9: np.int16,
    10: np.uint32,
    11: np.int32,
}
POSITION, NORMAL, TANGENT, WEIGHT, INDEX = 0, 1, 2, 12, 13
# mod.json physics name -> (path inside clothSerializeData, allowed range)
SPRING_FIELDS = {
    "springPower": (("springConstraint", "springPower"), (0.001, 0.5)),
    "limitDistance": (("springConstraint", "limitDistance"), (0.0, 0.5)),
    "normalLimitRatio": (("springConstraint", "normalLimitRatio"), (0.0, 1.0)),
    "damping": (("damping", "value"), (0.0, 1.0)),
    "gravity": (("gravity",), (0.0, 10.0)),
    "blendWeight": (("blendWeight",), (0.0, 1.0)),
    "localInertia": (("inertiaConstraint", "localInertia"), (0.0, 1.0)),
    "worldInertia": (("inertiaConstraint", "worldInertia"), (0.0, 1.0)),
    "movementSpeedLimit": (("inertiaConstraint", "movementSpeedLimit", "value"), (0.0, 20.0)),
    "localMovementSpeedLimit": (
        ("inertiaConstraint", "localMovementSpeedLimit", "value"),
        (0.0, 20.0),
    ),
}
PHYSICS_GROUPS = ("chest", "bust", "butt", "belly", "thighs")
REMOVABLE = ("skirt", "tail")  # mod.json remove_skirt / remove_tail
CAMERA_PREFAB_ROOT = "Assets/ResourcesAssets/Program/Camera"
CAMERA_FADE_FIELDS = frozenset(
    {
        "void_distance",
        "hide_distance",
        "void_start_angle",
        "void_max_angle",
        "void_npc_distance",
        "void_npc_radius",
        "void_npc_angle",
        "voidNpcRadius",
        "void_start_angle_mount",
        "void_max_angle_mount",
    }
)


def removable_bone(name: str, keyword: str) -> bool:
    low = name.lower()
    return keyword in low and not (keyword == "tail" and "hair" in low)  # not ponytails


def removable_parts(parts: list[str], keyword: str) -> list[str]:
    """Select outfit or separate animal-tail assets across eligible body types."""
    if keyword not in REMOVABLE:
        raise ValueError(f"unknown removal option {keyword!r}")
    kinds = {"cloth"} if keyword == "skirt" else {"cloth", "tail"}
    selected = []
    for part in dict.fromkeys(parts):
        match = re.search(r"/ast_1_(\d+)_([a-z]+)_\d+_(?:lod[0-5]|extra|extramobile)\.asset$", part, re.I)
        if match and supports_body_type(match.group(1)) and match.group(2).lower() in kinds:
            selected.append(part)
    return selected


BONE_SPRING = 10  # MagicaCloth2 ClothType.BoneSpring


class BoneSpringUnavailable(ValueError):
    """An outfit lacks the native template needed for custom jiggle physics."""
def disable_camera_fade(settings: dict) -> bool:
    """Disable character fade in one CameraColliderMain without disabling collision.

    Distances are non-negative and the camera pitch stays within -180..180 degrees. Moving
    the fade thresholds just outside those ranges means the fade paths never activate while
    leaving the component (and its camera collision handling) enabled.
    """
    if not CAMERA_FADE_FIELDS <= settings.keys():
        return False
    settings.update(
        {
            "void_distance": -1.0,
            "hide_distance": -2.0,
            "void_start_angle": -181.0,
            "void_max_angle": -182.0,
            "void_npc_distance": -1.0,
            "void_npc_radius": 0.0,
            "void_npc_angle": -181.0,
            "void_start_angle_mount": -181.0,
            "void_max_angle_mount": -182.0,
        }
    )
    return True


def set_spring_fields(csd: dict, params: dict) -> None:
    for name, value in params.items():
        if name not in SPRING_FIELDS:
            raise ValueError(f"unknown physics setting {name!r}")
        path, (lo, hi) = SPRING_FIELDS[name]
        node = csd
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = float(min(max(float(value), lo), hi))


def local_spring_template(local: dict, spring: dict) -> dict:
    """A BoneSpring tree using references valid in the outfit's component bundle.

    Bodies without breasts have no local BoneSpring to clone.  MagicaCloth components share
    one serialized type, so a game BoneSpring supplies its defaults while the local component
    supplies bundle-specific object/script pointers.
    """
    comp = copy.deepcopy(spring)
    for key in ("m_GameObject", "m_Enabled", "m_Script", "magicClothType"):
        if key in local:
            comp[key] = copy.deepcopy(local[key])
    comp["clothType"] = BONE_SPRING
    comp["clothSerializeData"]["clothType"] = BONE_SPRING
    return comp


LIMIT_DIRECTIONS = {  # mod.json limitAxis -> world direction (Unity space)
    "updown": np.array([0.0, 1.0, 0.0]),
    "frontback": np.array([0.0, 0.0, 1.0]),
    "side": np.array([1.0, 0.0, 0.0]),
}


def limit_axis(rotation: np.ndarray, direction: str = "updown") -> int:
    """Local axis (0 X/Right, 1 Y/Up, 2 Z/Forward) of a bone closest to a world direction.
    MagicaCloth2 uses it as the particle normal (clothSerializeData.normalAxis), which is
    the direction normalLimitRatio restricts."""
    return int(np.argmax(np.abs(LIMIT_DIRECTIONS[direction] @ rotation[:3, :3])))


def vertical_axis(rotation: np.ndarray) -> int:
    return limit_axis(rotation, "updown")


def carrier_split(weights, slots, slot_names, jiggle, z, groups):
    """Carrier jiggle skinning for one mesh.

    weights, slots: (n x k) influence weights and bone slots. slot_names: bone name of each
    existing slot. jiggle: (group, carrier name, new slot) per jiggle bone. z: (n x G) zone
    share per group. Each vertex gives z of its strongest carrier's weight to that
    carrier's jiggle bone (shares above 1 on one carrier are scaled down). Returns the k
    strongest influences (normalised) and the number of vertices that got jiggle weight."""
    n, k = weights.shape
    rows = np.arange(n)
    take = np.zeros_like(weights)
    extra = []
    for gi, group in enumerate(groups):
        pairs = {parent: slot for g, parent, slot in jiggle if g == group}
        if not pairs:
            continue
        jslot = np.array([pairs.get(name, -1) for name in slot_names] + [-1], dtype=np.int64)
        safe_i = np.where((slots >= 0) & (slots < len(slot_names)), slots, len(slot_names))
        elig = (jslot[safe_i] >= 0) & (weights > 0)
        masked = np.where(elig, weights, -1.0)
        best = np.argmax(masked, axis=1)
        zg = z[:, gi]
        has = (masked[rows, best] > 0) & (zg > 0.005)
        np.add.at(take, (rows[has], best[has]), zg[has])
        extra.append((has, best, jslot[safe_i[rows, best]], zg))
    if not extra:
        return weights, slots, 0
    scale = np.where(take > 1, 1.0 / np.maximum(take, 1e-9), 1.0)
    cols_w, cols_i = [weights * (1 - take * scale)], [slots]
    touched = np.zeros(n, dtype=bool)
    for has, best, js, zg in extra:
        cols_w.append(np.where(has, weights[rows, best] * zg * scale[rows, best], 0.0)[:, None])
        cols_i.append(np.where(has, js, 0)[:, None])
        touched |= has
    all_w = np.concatenate(cols_w, axis=1)
    all_i = np.concatenate(cols_i, axis=1)
    order = np.argsort(-all_w, axis=1, kind="stable")[:, :k]
    top_w = np.take_along_axis(all_w, order, axis=1)
    top_i = np.take_along_axis(all_i, order, axis=1)
    top_w /= np.maximum(top_w.sum(axis=1, keepdims=True), 1e-9)
    top_i[top_w == 0] = 0
    return top_w, top_i, int(touched.sum())


def crc_signed(text: str) -> int:
    value = zlib.crc32(text.encode())
    return value - (1 << 32) if value >= 1 << 31 else value


def vec(d):
    return np.array([d["x"], d["y"], d["z"]], dtype=np.float64)


def as_vec(v):
    return {"x": float(v[0]), "y": float(v[1]), "z": float(v[2])}


def mat_from(d):
    return np.array([[d[f"e{r}{c}"] for c in range(4)] for r in range(4)], dtype=np.float64)


def mat_to(m):
    return {f"e{r}{c}": float(m[r, c]) for r in range(4) for c in range(4)}


# --------------------------------------------------------------------------- mesh access
class VertexLayout:
    """Byte layout of Unity's interleaved vertex streams (streams aligned to 16 bytes)."""

    def __init__(self, vertex_data: dict):
        self.n = vertex_data["m_VertexCount"]
        self.channels = vertex_data["m_Channels"]
        strides: dict[int, int] = {}
        for c in self.channels:
            dim = c["dimension"] & 0xF
            if dim:
                end = c["offset"] + dim * FORMAT_SIZE[c["format"]]
                strides[c["stream"]] = max(strides.get(c["stream"], 0), end)
        self.stride = strides
        self.stream_offset = {}
        offset = 0
        for s in sorted(strides):
            offset = (offset + 15) // 16 * 16
            self.stream_offset[s] = offset
            offset += strides[s] * self.n
        self.total = offset

    def has(self, channel: int) -> bool:
        return channel < len(self.channels) and bool(self.channels[channel]["dimension"] & 0xF)

    def view(self, buf: bytearray, channel: int, dtype=None) -> np.ndarray:
        """Raw, writable channel storage. Normalized weights use weights/set_weights."""
        c = self.channels[channel]
        if dtype is None:
            if c["format"] not in FORMAT_DTYPE:
                raise ValueError(f"vertex channel {channel}: unsupported format {c['format']}")
            dtype = FORMAT_DTYPE[c["format"]]
        dim = c["dimension"] & 0xF
        stream = c["stream"]
        return np.ndarray(
            (self.n, dim),
            dtype=dtype,
            buffer=buf,
            offset=self.stream_offset[stream] + c["offset"],
            strides=(self.stride[stream], np.dtype(dtype).itemsize),
        )

    def weights(self, buf: bytearray) -> np.ndarray:
        """Decode Unity Float or UNorm blend weights without reinterpreting integers."""
        raw = self.view(buf, WEIGHT)
        fmt = self.channels[WEIGHT]["format"]
        if fmt in (0, 1):
            return raw.astype(np.float64)
        if fmt in (2, 4):
            return raw.astype(np.float64) / np.iinfo(raw.dtype).max
        raise ValueError(f"unsupported blend-weight format {fmt}")

    def set_weights(self, buf: bytearray, values, rows=slice(None)) -> None:
        """Write changed rows, retaining the native precision and adjacent bone indices."""
        raw = self.view(buf, WEIGHT)
        values = np.asarray(values, dtype=np.float64)
        if values.shape != raw[rows].shape or not np.isfinite(values).all() or (values < 0).any():
            raise ValueError("invalid blend weights")
        fmt = self.channels[WEIGHT]["format"]
        if fmt in (0, 1):
            raw[rows] = values.astype(raw.dtype)
        elif fmt in (2, 4):
            maximum = np.iinfo(raw.dtype).max
            sums = values.sum(axis=1, keepdims=True)
            if (sums <= 0).any():
                raise ValueError("compressed blend weights must have a positive sum")
            quantized = np.rint(values / sums * maximum).astype(np.int64)
            # Keep an exact unit sum after quantization; strongest influence absorbs rounding.
            quantized[np.arange(len(values)), np.argmax(values, axis=1)] += maximum - quantized.sum(axis=1)
            if (quantized < 0).any() or (quantized > maximum).any():
                raise ValueError("compressed blend weights exceed the storage range")
            raw[rows] = quantized.astype(raw.dtype)
        else:
            raise ValueError(f"unsupported blend-weight format {fmt}")


def index_buffer(tree: dict) -> np.ndarray:
    raw = tree["m_IndexBuffer"]
    raw = bytes(raw) if not isinstance(raw, (bytes, bytearray)) else raw
    return np.frombuffer(raw, dtype=np.uint16 if tree["m_IndexFormat"] == 0 else np.uint32)


def triangles(tree: dict) -> np.ndarray:
    idx = index_buffer(tree)
    size = 2 if tree["m_IndexFormat"] == 0 else 4
    tris = []
    for sm in tree["m_SubMeshes"]:
        if sm["topology"] != 0:
            continue
        first = sm["firstByte"] // size
        part = idx[first : first + sm["indexCount"]].astype(np.int64) + sm["baseVertex"]
        tris.append(part.reshape(-1, 3))
    return np.concatenate(tris) if tris else np.zeros((0, 3), dtype=np.int64)


def smooth_normals(pos: np.ndarray, tris: np.ndarray) -> np.ndarray:
    _, group = np.unique(np.round(pos, 5), axis=0, return_inverse=True)
    group = group.ravel()
    face = np.cross(pos[tris[:, 1]] - pos[tris[:, 0]], pos[tris[:, 2]] - pos[tris[:, 0]])
    acc = np.zeros((group.max() + 1, 3))
    for k in range(3):
        np.add.at(acc, group[tris[:, k]], face)
    n = acc[group]
    return n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)


def rotate_between(v: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Rotate each v by the rotation taking unit a to unit b (Rodrigues)."""
    k = np.cross(a, b)
    c = np.einsum("ij,ij->i", a, b)[:, None]
    kv = np.cross(k, v)
    kdot = np.einsum("ij,ij->i", k, v)[:, None]
    return v * c + kv + k * kdot / np.maximum(1 + c, 1e-6)


def transfer(src_pos: np.ndarray, src_val: np.ndarray, dst_pos: np.ndarray, k: int = 4):
    from ap_modding.spatial_transfer import transfer as nearest_transfer

    return nearest_transfer(src_pos, src_val, dst_pos, k)


# --------------------------------------------------------------------------- builder
@dataclass
class BuildReport:
    meshes: list = field(default_factory=list)
    bundles: int = 0
    packs: list = field(default_factory=list)
    notes: list = field(default_factory=list)


class ModBuilder:
    def __init__(self, loader: AssetLoader, mod_dir: Path | None, mod: dict | None = None):
        self.loader = loader
        self.dir = Path(mod_dir) if mod_dir is not None else Path(".")
        self.mod = (
            mod
            if mod is not None
            else json.loads((self.dir / "mod.json").read_text(encoding="utf-8"))
        )
        self.trees: dict[tuple, tuple[Obj, dict]] = {}  # (sfile id, path id) -> (obj, tree)
        self.new_objects: list[tuple[Obj, int, dict]] = []  # (template, path id, tree)
        self.ancestry: dict[int, tuple[int, str]] = {}  # bone hash -> (parent hash, name)
        self.report = BuildReport()
        self._spring_template: Obj | None = None

    # -- object cache: every object is read once and saved once
    def tree(self, obj: Obj) -> dict:
        key = (id(obj.sfile), obj.reader.path_id)
        if key not in self.trees:
            self.trees[key] = (obj, obj.tree())
        return self.trees[key][1]

    def part_object(self, path: str) -> Obj:
        return next(
            o for o in self.loader.objects_at(path, "MonoBehaviour") if "meshDatas" in o.tree()
        )

    # -- validation
    def validate(self) -> None:
        """Every part the mod names anywhere must be a supported body type."""
        parts = set(self.mod["parts"]) | {e["part"] for e in self.mod.get("edits", [])}
        parts |= set(self.mod.get("present_meshes", {}))
        for part in sorted(parts):
            match = re.search(r"/ast_1_(\d+)_", part)
            if not match or not supports_body_type(match.group(1)):
                raise ValueError(f"{part}: body type not supported; this mod cannot be built")
        validate_height(self.mod)
        if not 0.3 <= float(self.mod.get("skirt_length", 1.0)) <= 2.0:
            raise ValueError("skirt_length must be between 0.3 and 2.0")

    # -- fields from the creator's lod0 mesh
    def lod0_mesh(self, edit: dict) -> tuple[np.ndarray, dict]:
        part = self.part_object(edit["part"])
        md = next(m for m in part.tree()["meshDatas"] if m["meshName"] == edit["mesh"])
        mesh = self.loader.resolve(part, md["mesh"])
        tree = mesh.tree()
        layout = VertexLayout(tree["m_VertexData"])
        buf = bytearray(tree["m_VertexData"]["m_DataSize"])
        return layout.view(buf, POSITION, np.float32)[:, :3].astype(np.float64), tree

    def field(self, edit: dict, values: np.ndarray, points: np.ndarray, lod0: np.ndarray):
        """Full lod0 field: listed points get values, every other vertex gets zero."""
        out = np.zeros((len(lod0), values.shape[1]))
        hit = transfer(points, np.arange(len(points), dtype=np.float64)[:, None], lod0, k=1)
        nearest = hit[:, 0].round().astype(np.int64)
        close = np.linalg.norm(points[nearest] - lod0, axis=1) < 1e-4
        out[close] = values[nearest[close]]
        return out

    # -- per-mesh edits
    def apply_shape(self, tree, layout, buf, lod0, delta_field):
        pos = layout.view(buf, POSITION, np.float32)
        old = pos[:, :3].astype(np.float64)
        delta = transfer(lod0, delta_field, old)
        moving = np.linalg.norm(delta, axis=1) > 1e-7
        if not moving.any():
            return 0
        new = old + delta
        pos[:, :3] = new.astype(np.float32)
        tris = triangles(tree)
        if len(tris):
            a, b = smooth_normals(old, tris), smooth_normals(new, tris)
            changed = np.linalg.norm(a - b, axis=1) > 1e-6
            if layout.has(NORMAL):
                nrm = layout.view(buf, NORMAL, np.float32)
                nrm[changed, :3] = rotate_between(
                    nrm[changed, :3].astype(np.float64), a[changed], b[changed]
                )
            if layout.has(TANGENT):
                tan = layout.view(buf, TANGENT, np.float32)
                tan[changed, :3] = rotate_between(
                    tan[changed, :3].astype(np.float64), a[changed], b[changed]
                )
        lo, hi = new.min(axis=0), new.max(axis=0)
        tree["m_LocalAABB"] = {"m_Center": as_vec((lo + hi) / 2), "m_Extent": as_vec((hi - lo) / 2)}
        return int(moving.sum())

    def apply_remove(self, tree):
        size = len(index_buffer(tree)) * (2 if tree["m_IndexFormat"] == 0 else 4)
        if isinstance(tree["m_IndexBuffer"], (bytes, bytearray)):
            tree["m_IndexBuffer"] = bytes(size)
        else:
            tree["m_IndexBuffer"] = [0] * size

    def apply_skin(self, tree, layout, buf, new_bones, weights):
        """new_bones: list of (path hash uint32, bind pose 4x4); weights: n x len(new_bones)."""
        w_view = layout.weights(buf)
        i_view = layout.view(buf, INDEX)
        k = w_view.shape[1]
        base = len(tree["m_BoneNameHashes"])
        for path_hash, bind in new_bones:
            tree["m_BoneNameHashes"].append(int(path_hash))
            tree["m_BindPose"].append(mat_to(bind))
            tree["m_BonesAABB"].append({"m_Min": as_vec((0, 0, 0)), "m_Max": as_vec((0, 0, 0))})
        touched = np.nonzero(weights.max(axis=1) > 0.005)[0]
        keep = np.prod(1.0 - weights[touched], axis=1)
        old_w = w_view[touched].astype(np.float64) * keep[:, None]
        cand_w = np.concatenate([old_w, weights[touched]], axis=1)
        cand_i = np.concatenate(
            [
                i_view[touched].astype(np.int64),
                np.tile(np.arange(base, base + weights.shape[1]), (len(touched), 1)),
            ],
            axis=1,
        )
        order = np.argsort(-cand_w, axis=1)[:, :k]
        top_w = np.take_along_axis(cand_w, order, axis=1)
        top_i = np.take_along_axis(cand_i, order, axis=1)
        top_w /= np.maximum(top_w.sum(axis=1, keepdims=True), 1e-9)
        top_i[top_w == 0] = 0
        layout.set_weights(buf, top_w, touched)
        i_view[touched] = top_i.astype(i_view.dtype)
        return len(touched)

    def refresh_bone_bounds(self, tree, layout, buf):
        pos = layout.view(buf, POSITION, np.float32)[:, :3].astype(np.float64)
        if not (layout.has(WEIGHT) and layout.has(INDEX)):
            return
        w = layout.weights(buf)
        idx = layout.view(buf, INDEX).astype(np.int64)
        binds = np.array([mat_from(m) for m in tree["m_BindPose"]])
        nb = len(binds)
        lo = np.full((nb, 3), np.inf)
        hi = np.full((nb, 3), -np.inf)
        for slot in range(w.shape[1]):
            sel = w[:, slot] > 0
            bones = idx[sel, slot]
            local = (
                np.einsum("nij,nj->ni", binds[bones][:, :3, :3], pos[sel]) + binds[bones][:, :3, 3]
            )
            np.minimum.at(lo, bones, local)
            np.maximum.at(hi, bones, local)
        for j, aabb in enumerate(tree["m_BonesAABB"]):
            if np.isfinite(lo[j]).all():
                aabb["m_Min"], aabb["m_Max"] = as_vec(lo[j]), as_vec(hi[j])

    # -- skeleton helpers (Unity space, rest pose from a part's bone list)
    @staticmethod
    def bone_world(bones: list[dict]) -> dict[int, np.ndarray]:
        by = {b["boneHash"]: b for b in bones}
        cache: dict[int, np.ndarray] = {}

        def world(h):
            if h in cache:
                return cache[h]
            b = by[h]
            e = b["localEulerAngles"]
            local = np.eye(4)
            local[:3, :3] = quat_matrix(euler_to_quat(e["x"], e["y"], e["z"])) * vec(
                b["localScale"]
            )
            local[:3, 3] = vec(b["localPosition"])
            m = world(b["parentHash"]) @ local if b["parentHash"] in by else local
            cache[h] = m
            return m

        for h in by:
            world(h)
        return cache

    @staticmethod
    def bone_path(bones: list[dict], h: int) -> str:
        by = {b["boneHash"]: b for b in bones}
        names = []
        while h in by:
            names.append(by[h]["boneName"])
            h = by[h]["parentHash"]
        return "/".join(reversed(names))

    def jiggle_bone_entries(self, bones: list[dict]):
        """Part bone entries, world matrices and path hashes for the mod's jiggle bones."""
        worlds = self.bone_world(bones)
        for b in bones:  # remember every bone's parent (lower detail levels drop helpers)
            self.ancestry.setdefault(b["boneHash"], (b["parentHash"], b["boneName"]))
        entries = []
        for j in self.mod.get("jiggle", []):
            parent_hash = crc_signed(j["parent"])
            if parent_hash not in worlds:  # e.g. a twist bone missing at lod3: use its parent
                walk = parent_hash
                while walk not in worlds and walk in self.ancestry:
                    walk = self.ancestry[walk][0]
                if walk not in worlds:
                    raise ValueError(
                        f"jiggle bone {j['bone']}: parent {j['parent']} not in skeleton"
                    )
                name = next(b["boneName"] for b in bones if b["boneHash"] == walk)
                j, parent_hash = dict(j, parent=name), walk
            parent = worlds[parent_hash]
            head = np.array(j["head"], dtype=np.float64)
            local_pos = (np.linalg.inv(parent) @ np.append(head, 1.0))[:3]
            world = parent @ np.block([[np.eye(3), local_pos[:, None]], [np.zeros((1, 3)), 1]])
            entry = {
                "boneName": j["bone"],
                "boneHash": crc_signed(j["bone"]),
                "parentHash": parent_hash,
                "localPosition": as_vec(local_pos),
                "localEulerAngles": as_vec((0, 0, 0)),
                "localScale": as_vec((1, 1, 1)),
            }
            path = self.bone_path(bones, parent_hash) + "/" + j["bone"]
            entries.append((j, entry, world, zlib.crc32(path.encode())))
        return entries

    # -- MagicaCloth BoneSpring physics
    def physics_settings(self) -> tuple[dict[str, dict], bool]:
        """(settings per group, shared). Format 2 mods have one flat block for everything."""
        phys = self.mod.get("physics", {})
        if phys and all(k in SPRING_FIELDS for k in phys):
            return {group: dict(phys) for group in PHYSICS_GROUPS}, True
        unknown = set(phys) - set(PHYSICS_GROUPS)
        if unknown:
            raise ValueError(f"unknown physics groups: {sorted(unknown)}")
        return phys, self.mod.get("physics_mode") == "shared"

    def game_spring_template(self) -> Obj:
        """Find one game BoneSpring to provide defaults for outfits that have none."""
        if self._spring_template is not None:
            return self._spring_template
        pattern = "Assets/ResourcesAssets/Character/MagicaCloth2/ast_1_%_cloth_%.asset"
        for path in self.loader.catalog.search(pattern, limit=1000):
            for holder in self.loader.objects_at(path, "MonoBehaviour"):
                tree = holder.tree()
                for pptr in tree.get("magicaCloth2ComponentDatas", []):
                    component = self.loader.resolve(holder, pptr)
                    if component is not None and component.tree().get("clothType") == BONE_SPRING:
                        self._spring_template = component
                        return component
        raise ValueError("the game has no BoneSpring physics component to use as a template")

    def cloth_components(self, outfit_part: str):
        """The outfit's MagicaCloth2 list object, its chest BoneSpring and that one's PPtr."""
        match = re.search(r"ast_(1_\d+_cloth_\d+)_", outfit_part)
        if not match:
            raise BoneSpringUnavailable(f"{outfit_part}: not an outfit physics asset")
        part_name = match.group(1)
        list_path = f"Assets/ResourcesAssets/Character/MagicaCloth2/ast_{part_name}.asset"
        try:
            self.loader.catalog.by_path(list_path)
        except KeyError:
            raise BoneSpringUnavailable(f"{part_name}: no MagicaCloth2 asset") from None
        holder = next(
            (o for o in self.loader.objects_at(list_path, "MonoBehaviour")
             if "magicaCloth2ComponentDatas" in o.tree()),
            None,
        )
        if holder is None:
            raise BoneSpringUnavailable(f"{part_name}: no MagicaCloth2 component list")
        components = []
        for pptr in holder.tree()["magicaCloth2ComponentDatas"]:
            comp = self.loader.resolve(holder, pptr)
            if comp is None:
                continue
            info = comp.tree()
            components.append((comp, info["m_Name"], pptr, info.get("clothType") == BONE_SPRING))
        springs = [component for component in components if component[3]]
        if not components:
            raise ValueError(f"{part_name}: outfit has no MagicaCloth physics component")
        if not springs:
            self.report.notes.append(f"{part_name}: creating BoneSpring physics")
            comp, _, pptr, _ = components[0]
            return holder, comp, pptr, False
        chest = next((s for s in springs if s[1].endswith("_XX")), springs[0])
        return holder, chest[0], chest[2], True

    def compatible_edits(self, edits: list[dict]) -> list[dict]:
        """Skip only custom skinning on outfits without a native spring template.

        Do this before changing meshes or bones, so original weights remain intact.
        Geometry, removal, and fade edits are unaffected. Never mask other errors.
        """
        unsupported = set()
        for part in sorted({e["part"] for e in edits if e["action"] == "skin"}):
            try:
                self.cloth_components(part)
            except BoneSpringUnavailable as exc:
                unsupported.add(part)
                self.report.notes.append(f"Jiggle skipped: {exc}; keeping original skin weights")
        return [e for e in edits if e["action"] != "skin" or e["part"] not in unsupported]

    def apply_physics(self, outfit_part: str, entries) -> None:
        settings, shared = self.physics_settings()
        holder, chest, chest_pptr, has_spring = self.cloth_components(outfit_part)
        if shared:
            if has_spring:
                self.add_to_chest_spring(chest, entries, settings.get("chest", {}))
            else:
                self.add_spring_component(
                    holder, chest, chest_pptr, "body", entries, settings.get("chest", {})
                )
            return
        if has_spring and settings.get("chest"):
            set_spring_fields(self.tree(chest)["clothSerializeData"], settings["chest"])
            self.report.notes.append(f"chest spring settings -> {chest.tree()['m_Name']}")
        zones: dict[str, list] = {}
        for item in entries:
            zones.setdefault(item[0]["zone"], []).append(item)
        for zone, items in zones.items():
            params = settings.get(zone, {})
            self.add_spring_component(holder, chest, chest_pptr, zone, items, params)

    def add_to_chest_spring(self, chest: Obj, entries, params: dict) -> None:
        """Format 2: jiggle bones become extra fixed points of the chest component."""
        ct = self.tree(chest)
        for _, entry, world, _ in entries:
            if entry["boneHash"] in ct["useTranHashList"]:
                continue
            ct["rootTranHashList"].append(entry["boneHash"])
            ct["useTranHashList"].append(entry["boneHash"])
            ct["useTranPosList"].append(entry["localPosition"])
            ct["useTranQuaList"].append({"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0})
            ct["useTranScaleList"].append({"x": 1.0, "y": 1.0, "z": 1.0})
            ct["selectionData"]["positions"].append(as_vec(world[:3, 3]))
            ct["selectionData"]["attributes"].append({"Value": 1})  # fixed: springs like the chest
        set_spring_fields(ct["clothSerializeData"], params)
        self.report.notes.append(f"shared spring: {len(entries)} jiggle bones -> {ct['m_Name']}")

    def add_spring_component(
        self, holder: Obj, chest: Obj, chest_pptr: dict, zone: str, entries, params: dict
    ) -> None:
        """A new BoneSpring component for one zone, registered like the game's own: an object
        in the components bundle (with a container entry), listed in the outfit's
        MagicaCloth2 list and in that list's preload range."""
        local = chest.tree()
        spring = (
            local
            if local.get("clothType") == BONE_SPRING
            else self.game_spring_template().tree()
        )
        comp = local_spring_template(local, spring)
        suffix = "AP" + zone.capitalize()
        comp["m_Name"] = local["m_Name"].rsplit("_", 1)[0] + "_" + suffix
        comp["nodeName"] = local["nodeName"].rsplit("_", 1)[0] + "_" + suffix
        comp["nodeHash"] = crc_signed(comp["nodeName"])
        hashes = [entry["boneHash"] for _, entry, _, _ in entries]
        comp["rootTranHashList"] = list(hashes)
        comp["useTranHashList"] = list(hashes)
        comp["useTranPosList"] = [dict(entry["localPosition"]) for _, entry, _, _ in entries]
        comp["useTranQuaList"] = [{"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0} for _ in entries]
        comp["useTranScaleList"] = [{"x": 1.0, "y": 1.0, "z": 1.0} for _ in entries]
        comp["colliderHashList"] = []
        comp["selectionData"]["positions"] = [as_vec(world[:3, 3]) for _, _, world, _ in entries]
        comp["selectionData"]["attributes"] = [{"Value": 1} for _ in entries]  # fixed points
        csd = comp["clothSerializeData"]
        params = dict(params)
        direction = params.pop("limitAxis", "updown")
        if direction not in LIMIT_DIRECTIONS:
            raise ValueError(f"limitAxis must be one of {sorted(LIMIT_DIRECTIONS)}")
        votes = [limit_axis(world, direction) for _, _, world, _ in entries]
        csd["normalAxis"] = max(set(votes), key=votes.count)
        set_spring_fields(csd, params)

        sfile = chest.sfile
        path_id = self.new_path_id(sfile, comp["m_Name"])
        self.new_objects.append((chest, path_id, comp))
        # container entry + preload range in the components bundle
        bundle = self.tree(self.asset_bundle(sfile))
        tpl_id = chest.reader.path_id
        tpl_path = next(
            path for path, info in bundle["m_Container"] if info["asset"]["m_PathID"] == tpl_id
        )
        start = len(bundle["m_PreloadTable"])
        bundle["m_PreloadTable"] += [
            dict(comp["m_Script"]),
            {"m_FileID": 0, "m_PathID": path_id},
        ]
        pair = type(bundle["m_Container"][0])
        new_path = tpl_path.rsplit("_", 1)[0] + "_" + suffix + ".asset"
        info = {
            "preloadIndex": start,
            "preloadSize": 2,
            "asset": {"m_FileID": 0, "m_PathID": path_id},
        }
        bundle["m_Container"].append(pair((new_path, info)))
        bundle["m_Container"].sort(key=lambda item: item[0])
        # the outfit's component list and its preload range
        pptr = {"m_FileID": chest_pptr["m_FileID"], "m_PathID": path_id}
        self.tree(holder)["magicaCloth2ComponentDatas"].append(pptr)
        list_bundle = self.tree(self.asset_bundle(holder.sfile))
        holder_id = holder.reader.path_id
        table = list_bundle["m_PreloadTable"]
        for _, entry in list_bundle["m_Container"]:
            if entry["asset"]["m_FileID"] != 0 or entry["asset"]["m_PathID"] != holder_id:
                continue
            first, size = entry["preloadIndex"], entry["preloadSize"]
            span = table[first : first + size] + [pptr]
            span.sort(key=lambda p: (p["m_FileID"], p["m_PathID"]))
            table[first : first + size] = span
            entry["preloadSize"] = size + 1
            for _, other in list_bundle["m_Container"]:
                if other is not entry and other["preloadIndex"] > first:
                    other["preloadIndex"] += 1
        self.report.notes.append(
            f"{zone}: own spring ({len(entries)} bones, normal axis {csd['normalAxis']}) -> "
            f"{comp['m_Name']}"
        )

    def asset_bundle(self, sfile) -> Obj:
        reader = next(o for o in sfile.objects.values() if o.type.name == "AssetBundle")
        return Obj(reader, sfile)

    def new_path_id(self, sfile, name: str) -> int:
        taken = set(sfile.objects) | {pid for _, pid, _ in self.new_objects}
        pid = int.from_bytes(hashlib.sha1(name.encode()).digest()[:8], "little", signed=True)
        while pid in taken or pid == 0:
            pid += 1
        return pid

    # -- main
    def deleted_mesh_edits(self) -> list[dict]:
        """ "remove" edits for meshes of a part that were deleted in Blender (format 3 mods
        list the meshes still present per part)."""
        out = []
        listed = {(e["part"], e["mesh"]) for e in self.mod["edits"] if e["action"] == "remove"}
        for part_path, present in self.mod.get("present_meshes", {}).items():
            part = self.part_object(part_path)
            for md in part.tree()["meshDatas"]:
                name = md["meshName"]
                if name not in present and (part_path, name) not in listed:
                    out.append({"part": part_path, "mesh": name, "action": "remove"})
                    self.report.notes.append(f"{name}: deleted in Blender -> removed")
        return out

    def progress(self, text: str) -> None:
        """Phase report for long builds; the caller sets `progress_log`. No effect on output."""
        report = getattr(self, "progress_log", None)
        if report is not None:
            report(text)

    def build(self) -> None:
        self.validate()
        edits = self.compatible_edits(self.mod["edits"] + self.deleted_mesh_edits())
        families: dict[str, list[dict]] = {}
        for e in edits:
            families.setdefault(e["part"], []).append(e)
        self.progress(f"Applying {len(edits)} mesh edits to {len(families)} outfit parts")
        jiggle_entries_by_part: dict[str, list] = {}
        for part_path, part_edits in families.items():
            stem = part_stem(part_path)
            lod0_fields = {}
            for e in part_edits:
                if e["action"] in ("shape", "skin"):
                    lod0, _ = self.lod0_mesh(e)
                    with np.load(self.dir / e["file"]) as npz:  # closed: never locks the edit
                        data = {k: npz[k] for k in npz.files}
                    points = data["orig"].astype(np.float64)
                    if e["action"] == "shape":
                        values = data["new"].astype(np.float64) - points
                        lod0_fields[(e["mesh"], "shape")] = (
                            lod0,
                            self.field(e, values, points, lod0),
                        )
                    else:
                        values = data["weights"].astype(np.float64)
                        carrier = "groups" in data
                        names = [str(b) for b in data["groups" if carrier else "bones"]]
                        lod0_fields[(e["mesh"], "skin")] = (
                            lod0,
                            self.field(e, values, points, lod0),
                            names,
                            carrier,
                        )
            for suffix in LOD_SUFFIXES:
                path = f"{stem}_{suffix}.asset"
                try:
                    part = self.part_object(path)
                except (KeyError, StopIteration):
                    continue
                adds_bones = any(e["action"] == "skin" for e in part_edits)
                ptree = self.tree(part) if adds_bones else part.tree()
                for md in ptree["meshDatas"]:
                    name = md["meshName"]
                    mine = [e for e in part_edits if e["mesh"] == name]
                    if not mine:
                        continue
                    mesh = self.loader.resolve(part, md["mesh"])
                    if mesh is None:
                        continue
                    tree = self.tree(mesh)
                    layout = VertexLayout(tree["m_VertexData"])
                    buf = bytearray(tree["m_VertexData"]["m_DataSize"])
                    note = {"part": path.split("/")[-1], "mesh": name, "vertices": layout.n}
                    if any(e["action"] == "remove" for e in mine):
                        self.apply_remove(tree)
                        note["removed"] = True
                    if (name, "shape") in lod0_fields:
                        lod0, delta = lod0_fields[(name, "shape")]
                        note["moved"] = self.apply_shape(tree, layout, buf, lod0, delta)
                    if (name, "skin") in lod0_fields:
                        lod0, wfield, bone_names, carrier = lod0_fields[(name, "skin")]
                        entries = self.jiggle_bone_entries(md["bones"])
                        jiggle_entries_by_part.setdefault(part_path, entries)
                        weights = transfer(
                            lod0, wfield, layout.view(buf, POSITION, np.float32)[:, :3]
                        )
                        if carrier:
                            note["skinned"] = self.apply_carrier_skin(
                                tree, layout, buf, md["bones"], entries, weights, bone_names
                            )
                            for _, entry, _, _ in entries:
                                if all(b["boneHash"] != entry["boneHash"] for b in md["bones"]):
                                    md["bones"].append(dict(entry))
                                md["useBoneHashes"].append(entry["boneHash"])
                            self.refresh_bone_bounds(tree, layout, buf)
                            tree["m_VertexData"]["m_DataSize"] = bytes(buf)
                            self.report.meshes.append(note)
                            continue
                        columns = [
                            weights[:, bone_names.index(j["bone"])]
                            if j["bone"] in bone_names
                            else np.zeros(len(weights))
                            for j, *_ in entries
                        ]
                        weights = np.stack(columns, axis=1)
                        new_bones = [
                            (path_hash, np.linalg.inv(world)) for _, _, world, path_hash in entries
                        ]
                        note["skinned"] = self.apply_skin(tree, layout, buf, new_bones, weights)
                        for _, entry, _, _ in entries:
                            if all(b["boneHash"] != entry["boneHash"] for b in md["bones"]):
                                md["bones"].append(dict(entry))
                            md["useBoneHashes"].append(entry["boneHash"])
                    if "moved" in note or "skinned" in note:
                        self.refresh_bone_bounds(tree, layout, buf)
                    tree["m_VertexData"]["m_DataSize"] = bytes(buf)
                    self.report.meshes.append(note)
        for keyword in REMOVABLE:
            if self.mod.get(f"remove_{keyword}"):
                self.remove_by_bones(keyword)
        if abs(float(self.mod.get("skirt_length", 1.0)) - 1.0) > 1e-6:
            self.apply_skirt_length(float(self.mod["skirt_length"]))
        for part_path, entries in jiggle_entries_by_part.items():
            self.apply_physics(part_path, entries)
        from ap_modding.body_repair import apply_body_repairs

        apply_body_repairs(self)
        self.progress("Applying height and proportions")
        apply_height(self)
        if self.mod.get("remove_fade"):
            count = self.apply_no_camera_fade()
            self.report.notes.append(f"camera fade off in {count} camera presets")

    # -- camera fade (the character turns see-through when the camera looks up from below)
    def apply_no_camera_fade(self) -> int:
        """Disable the shared camera fade for every character, rigged or otherwise."""
        paths = self.loader.catalog.search(f"{CAMERA_PREFAB_ROOT}/%.prefab", limit=1000)
        changed, seen = 0, set()
        for path in sorted(set(paths)):
            for obj in self.loader.objects_at(path, "MonoBehaviour"):
                key = (id(obj.sfile), obj.reader.path_id)
                if key in seen:
                    continue
                tree = obj.tree()
                if CAMERA_FADE_FIELDS <= tree.keys():
                    seen.add(key)
                    self.trees[key] = (obj, tree)
                    if disable_camera_fade(tree):
                        changed += 1
        if not changed:
            raise RuntimeError("the game's global camera fade settings were not found")
        return changed

    # -- carrier jiggle skinning (format 4)
    def apply_carrier_skin(self, tree, layout, buf, bones, entries, z, groups) -> int:
        w_view = layout.weights(buf)
        i_view = layout.view(buf, INDEX)
        path_name = {
            zlib.crc32(self.bone_path(bones, b["boneHash"]).encode()): b["boneName"] for b in bones
        }
        slot_names = [path_name.get(int(h) & 0xFFFFFFFF, "") for h in tree["m_BoneNameHashes"]]
        base = len(slot_names)
        jiggle = []
        for n, (j, _, world, path_hash) in enumerate(entries):
            tree["m_BoneNameHashes"].append(int(path_hash))
            tree["m_BindPose"].append(mat_to(np.linalg.inv(world)))
            tree["m_BonesAABB"].append({"m_Min": as_vec((0, 0, 0)), "m_Max": as_vec((0, 0, 0))})
            jiggle.append((j.get("group", ""), j["parent"], base + n))
        top_w, top_i, touched = carrier_split(
            w_view.astype(np.float64), i_view.astype(np.int64), slot_names, jiggle, z, groups
        )
        layout.set_weights(buf, top_w)
        i_view[:] = top_i.astype(i_view.dtype)
        return touched

    # -- removing skirts or tails that are part of the outfit mesh
    def remove_by_bones(self, keyword: str) -> None:
        """Collapse triangles influenced by skirt or tail bones on eligible selected parts.
        Separate animal-tail assets are included for tail removal; unrelated parts remain.
        """
        removed = 0
        for part_path in removable_parts(self.mod["parts"], keyword):
            stem = part_stem(part_path)
            for suffix in LOD_SUFFIXES:
                try:
                    part = self.part_object(f"{stem}_{suffix}.asset")
                except (KeyError, StopIteration):
                    continue
                for md in part.tree()["meshDatas"]:
                    mesh = self.loader.resolve(part, md["mesh"])
                    if mesh is not None:
                        removed += self.remove_triangles(self.tree(mesh), md["bones"], keyword)
        self.report.notes.append(f"{keyword}: {removed} triangles removed")

    def remove_triangles(self, tree, bones, keyword) -> int:
        layout = VertexLayout(tree["m_VertexData"])
        if not (layout.has(WEIGHT) and layout.has(INDEX)):
            return 0
        buf = bytearray(tree["m_VertexData"]["m_DataSize"])
        w = layout.weights(buf)
        idx = layout.view(buf, INDEX).astype(np.int64)
        path_name = {
            zlib.crc32(self.bone_path(bones, b["boneHash"]).encode()): b["boneName"] for b in bones
        }
        names = [path_name.get(int(h) & 0xFFFFFFFF, "") for h in tree["m_BoneNameHashes"]]
        hit = np.array([removable_bone(n, keyword) for n in names] + [False])
        share = (w * hit[np.clip(idx, 0, len(names))]).sum(axis=1)
        gone = share >= 0.3
        if not gone.any():
            return 0
        size = 2 if tree["m_IndexFormat"] == 0 else 4
        indices = index_buffer(tree).copy()
        count = 0
        for sm in tree["m_SubMeshes"]:
            if sm["topology"] != 0:
                continue
            first = sm["firstByte"] // size
            tri = indices[first : first + sm["indexCount"]].reshape(-1, 3)
            verts = tri.astype(np.int64) + sm["baseVertex"]
            drop = gone[np.clip(verts, 0, len(gone) - 1)].any(axis=1)
            tri[drop] = tri[drop][:, :1]  # all three corners on one vertex: nothing drawn
            count += int(drop.sum())
        raw = indices.tobytes()
        tree["m_IndexBuffer"] = (
            raw if isinstance(tree["m_IndexBuffer"], (bytes, bytearray)) else list(raw)
        )
        return count

    # -- skirt length
    @staticmethod
    def skirt_bones(bones: list[dict]) -> tuple[set, set]:
        """(all skirt bones, the ones whose local offset scales: parent is a skirt bone)."""
        names = {b["boneHash"]: b["boneName"].lower() for b in bones}
        skirt = {h for h, n in names.items() if "skirt" in n}
        scaled = {
            b["boneHash"] for b in bones if b["boneHash"] in skirt and b["parentHash"] in skirt
        }
        return skirt, scaled

    def apply_skirt_length(self, scale: float) -> None:
        old_world = new_world = None
        changed = set()
        for part_path in self.mod["parts"]:
            stem = part_stem(part_path)
            for suffix in LOD_SUFFIXES:
                try:
                    part = self.part_object(f"{stem}_{suffix}.asset")
                except (KeyError, StopIteration):
                    continue
                ptree = self.tree(part)
                for md in ptree["meshDatas"]:
                    bones = md["bones"]
                    skirt, scaled = self.skirt_bones(bones)
                    if not scaled:
                        continue
                    before = self.bone_world(bones)
                    for b in bones:
                        if b["boneHash"] in scaled:
                            b["localPosition"] = {
                                a: v * scale for a, v in b["localPosition"].items()
                            }
                    world = self.bone_world(bones)
                    if "_cloth_" in part_path and old_world is None:
                        old_world, new_world, changed = before, world, scaled
                    # Do not rebuild m_BindPose from `world`: a rest transform multiplied
                    # by its newly regenerated inverse bind pose is the identity, which
                    # cancels the skirt-length change at render time. Keeping the original
                    # inverse bind pose makes vertices follow the shortened/lengthened bones.
        if old_world is None:
            self.report.notes.append("skirt length: no skirt bones in this outfit")
            return
        outfit = next(p for p in self.mod["parts"] if "_cloth_" in p)
        self.scale_cloth_chains(outfit, scale, old_world, new_world, changed)
        self.report.notes.append(f"skirt length x{scale:.2f}: {len(changed)} skirt bones moved")

    def scale_cloth_chains(self, outfit_part, scale, old_world, new_world, scaled) -> None:
        """Rest data of the outfit's cloth physics for the moved skirt bones."""
        part_name = re.search(r"ast_(1_\d+_cloth_\d+)_", outfit_part).group(1)
        list_path = f"Assets/ResourcesAssets/Character/MagicaCloth2/ast_{part_name}.asset"
        holder = next(
            o
            for o in self.loader.objects_at(list_path, "MonoBehaviour")
            if "magicaCloth2ComponentDatas" in o.tree()
        )
        moved = [h for h in old_world if np.abs(new_world[h] - old_world[h]).max() > 1e-7]
        old_pos = np.array([old_world[h][:3, 3] for h in moved])
        for pptr in holder.tree()["magicaCloth2ComponentDatas"]:
            comp = self.loader.resolve(holder, pptr)
            if not set(comp.tree()["useTranHashList"]) & set(moved):
                continue
            ct = self.tree(comp)
            for k, h in enumerate(ct["useTranHashList"]):
                if h in scaled:
                    lp = ct["useTranPosList"][k]
                    ct["useTranPosList"][k] = {a: v * scale for a, v in lp.items()}
            for k, p in enumerate(ct["selectionData"]["positions"]):
                dist = np.linalg.norm(old_pos - vec(p), axis=1)
                if len(dist) and dist.min() < 1e-4:
                    h = moved[int(np.argmin(dist))]
                    ct["selectionData"]["positions"][k] = as_vec(new_world[h][:3, 3])

    # -- writing bundles, packs and the catalog
    def save_trees(self) -> set:
        """Write every modified object back into its bundle environment; return the bundles."""
        refs = set()
        for obj, tree in self.trees.values():
            obj.reader.save_typetree(tree)
            refs.add(self.loader.ref_of(obj.sfile))
        for template, path_id, tree in self.new_objects:  # new objects: copy the template's type
            r = template.reader
            reader = type(r)(
                r.assets_file,
                r.reader,
                path_id,
                r.type_id,
                r.serialized_type,
                r.class_id,
                r.type,
                r.byte_start,
                r.byte_size,
                r.is_destroyed,
                r.is_stripped,
            )
            reader.save_typetree(tree)
            template.sfile.objects[path_id] = reader
            refs.add(self.loader.ref_of(template.sfile))
        return refs

    def contribute(self, patch, new_bundles: dict) -> None:
        """Splice rebuilt bundles into their packs and the client catalog."""
        install = self.loader.install
        packs: dict = {}
        for ref, data in new_bundles.items():
            packs.setdefault(ref.file(install), {})[ref.offset] = data
        for target, replacements in packs.items():
            patch.splice(current_manifest(install), target, replacements, owner=self.mod["name"])
            self.report.packs.append(target.name)
        self.report.bundles = len(new_bundles)

    def stage(self, out_dir: Path) -> dict:
        """Stage this mod alone (see selection.build_selection for combinations)."""
        from ap_modding.patchset import PatchSet, rebuild_bundles

        patch = PatchSet(self.loader.install)
        self.new_bundles = rebuild_bundles(self.loader, self.save_trees())
        self.contribute(patch, self.new_bundles)
        return patch.stage(out_dir, {"mods": [self.mod["name"]], "english": False})


class StagedLoader(AssetLoader):
    """Reads bundles from a staging folder (patched packs + catalog) instead of the game,
    so a built mod can be inspected or exported before it is installed."""

    def __init__(self, install, catalog_path: Path, stage_dir: Path):
        super().__init__(install, catalog_path)
        from ap_modding.yoo_manifest import Manifest

        self.stage_dir = Path(stage_dir)
        old = Manifest.load(original_path(install, current_manifest(install)))
        new_path = self.stage_dir / current_manifest(install).relative_to(install.root)
        new = Manifest.load(new_path)
        self.moved: dict[tuple[str, int], tuple[Path, int, int]] = {}
        plan = json.loads((self.stage_dir / "plan.json").read_text(encoding="utf-8"))
        for f in plan["files"]:
            if not f["path"].endswith(".r"):
                continue
            stem = Path(f["path"]).stem
            try:
                before = old.bundles_in_pack(old.pack_index(stem))
            except KeyError:  # a pack of another catalog (e.g. the English text file)
                continue
            after = {
                rec: (off, size) for off, size, rec in new.bundles_in_pack(new.pack_index(stem))
            }
            for off, _, rec in before:
                self.moved[(Path(f["path"]).name, off)] = (self.stage_dir / f["path"], *after[rec])

    def bundle(self, ref):
        hit = self.moved.get((ref.pack, ref.offset))
        if hit is None:
            return super().bundle(ref)
        env = self._bundles.get(ref)
        if env is None:
            path, off, size = hit
            with path.open("rb") as fh:
                fh.seek(off)
                env = self.unitypy.load(fh.read(size))
            self._bundles[ref] = env
            for _, sfile in self._serialized_files(env):
                self._sfile_ref[id(sfile)] = ref
        return env
