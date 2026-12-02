"""Decode the client's generic AnimationClips into per-frame bone poses.

Clips bind Transform curves by CRC32 of the bone path ("Global/Hips/..."). Curves live
in three blocks (streamed cubic keys, dense samples, constants) indexed in binding
order: position/scale/euler bindings use 3 curves, quaternion bindings 4, anything
else 1. Output is Unity-space world matrices per frame, which the Blender add-on turns
into a pose without depending on how Blender's importer oriented the bones.
"""

from __future__ import annotations

import bisect
import struct
import zlib
from collections import defaultdict
from pathlib import Path

import numpy as np

from ap_modding.assets import AssetLoader
from ap_modding.export_gltf import euler_to_quat, quat_matrix

TRANSFORM = 4
DIMS = {1: 3, 2: 4, 3: 3, 4: 3}


class Skeleton:
    def __init__(self):
        self.bones: dict[int, dict] = {}  # name hash -> {name, parent, pos, rot, scale}

    def add_part(self, loader: AssetLoader, part_path: str) -> None:
        for obj in loader.objects_at(part_path, "MonoBehaviour"):
            tree = obj.tree()
            for md in tree.get("meshDatas", []):
                for b in md["bones"]:
                    if b["boneHash"] in self.bones:
                        continue
                    e = b["localEulerAngles"]
                    self.bones[b["boneHash"]] = {
                        "name": b["boneName"],
                        "parent": b["parentHash"],
                        "pos": np.array([b["localPosition"][k] for k in "xyz"]),
                        "rot": euler_to_quat(e["x"], e["y"], e["z"]),
                        "scale": np.array([b["localScale"][k] for k in "xyz"]),
                    }

    def order(self) -> list[int]:
        """Bones sorted so parents come before children."""
        out, seen = [], set()

        def visit(h):
            if h in seen or h not in self.bones:
                return
            parent = self.bones[h]["parent"]
            if parent in self.bones:
                visit(parent)
            seen.add(h)
            out.append(h)

        for h in self.bones:
            visit(h)
        return out

    def path(self, h: int) -> str:
        names = []
        while h in self.bones:
            names.append(self.bones[h]["name"])
            h = self.bones[h]["parent"]
        return "/".join(reversed(names))


def _trs(pos, rot, scale) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = quat_matrix(rot / (np.linalg.norm(rot) + 1e-12)) * scale
    m[:3, 3] = pos
    return m


class Curves:
    """Evaluates every curve of one clip at arbitrary times."""

    def __init__(self, clip_tree: dict):
        data = clip_tree["m_MuscleClip"]["m_Clip"]["data"]
        streamed, dense, const = data["m_StreamedClip"], data["m_DenseClip"], data["m_ConstantClip"]
        self.n_streamed = streamed["curveCount"]
        self.n_dense = dense["m_CurveCount"]
        self.constant = np.array(const["data"], dtype=np.float64)
        self.dense_rate = dense["m_SampleRate"] or 30.0
        self.dense_begin = dense["m_BeginTime"]
        frames = dense["m_FrameCount"]
        samples = np.array(dense["m_SampleArray"], dtype=np.float64)
        self.dense = samples.reshape(frames, self.n_dense) if frames and self.n_dense else None
        self.keys: dict[int, list] = defaultdict(list)
        raw = np.array(streamed["data"], dtype=np.uint32).tobytes()
        pos = 0
        while pos + 8 <= len(raw):
            time, count = struct.unpack_from("<fi", raw, pos)
            pos += 8
            for _ in range(count):
                index = struct.unpack_from("<i", raw, pos)[0]
                coeff = struct.unpack_from("<4f", raw, pos + 4)
                pos += 20
                if np.isfinite(time) and abs(time) < 1e6:
                    self.keys[index].append((time, *coeff))
        for index in self.keys:
            self.keys[index].sort()
        self.key_times = {i: [k[0] for k in ks] for i, ks in self.keys.items()}

    def value(self, index: int, t: float) -> float | None:
        if index < self.n_streamed:
            keys = self.keys.get(index)
            if not keys:
                return None
            i = max(bisect.bisect_right(self.key_times[index], t) - 1, 0)
            time, a, b, c, d = keys[i]
            dt = max(t - time, 0.0)
            return ((a * dt + b) * dt + c) * dt + d
        index -= self.n_streamed
        if index < self.n_dense:
            if self.dense is None:
                return None
            f = (t - self.dense_begin) * self.dense_rate
            f0 = int(np.clip(np.floor(f), 0, len(self.dense) - 1))
            f1 = min(f0 + 1, len(self.dense) - 1)
            w = float(np.clip(f - f0, 0, 1))
            return (1 - w) * self.dense[f0, index] + w * self.dense[f1, index]
        index -= self.n_dense
        return float(self.constant[index]) if index < len(self.constant) else None


def sample_clip(clip_tree: dict, skeleton: Skeleton, fps: float = 30.0) -> dict:
    """World matrices (Unity space) for every skeleton bone at every frame of the clip."""
    curves = Curves(clip_tree)
    muscle = clip_tree["m_MuscleClip"]
    start, stop = muscle["m_StartTime"], muscle["m_StopTime"]
    times = np.arange(start, stop + 1e-6, 1.0 / fps)
    by_path = {zlib.crc32(skeleton.path(h).encode()): h for h in skeleton.bones}
    # binding -> (bone hash, attribute, first curve index)
    channels = []
    index = 0
    for binding in clip_tree["m_ClipBindingConstant"]["genericBindings"]:
        dims = DIMS.get(binding["attribute"], 1) if binding["typeID"] == TRANSFORM else 1
        if binding["typeID"] == TRANSFORM and binding["path"] in by_path:
            channels.append((by_path[binding["path"]], binding["attribute"], index))
        index += dims
    order = skeleton.order()
    slot = {h: i for i, h in enumerate(order)}
    rest_local = [
        _trs(skeleton.bones[h]["pos"], skeleton.bones[h]["rot"], skeleton.bones[h]["scale"])
        for h in order
    ]
    parents = [slot.get(skeleton.bones[h]["parent"], -1) for h in order]

    def worlds(locals_):
        out = np.empty((len(order), 4, 4))
        for i, m in enumerate(locals_):
            out[i] = m if parents[i] < 0 else out[parents[i]] @ m
        return out

    rest_world = worlds(rest_local)
    frames = np.empty((len(times), len(order), 4, 4))
    for f, t in enumerate(times):
        pos = {h: skeleton.bones[h]["pos"].copy() for h in order}
        rot = {h: skeleton.bones[h]["rot"].copy() for h in order}
        scale = {h: skeleton.bones[h]["scale"].copy() for h in order}
        for h, attribute, first in channels:
            n = DIMS[attribute]
            values = [curves.value(first + k, t) for k in range(n)]
            if any(v is None for v in values):
                continue
            if attribute == 1:
                pos[h] = np.array(values)
            elif attribute == 2:
                rot[h] = np.array(values)
            elif attribute == 3:
                scale[h] = np.array(values)
            else:
                rot[h] = euler_to_quat(*values)
        frames[f] = worlds([_trs(pos[h], rot[h], scale[h]) for h in order])
    return {
        "names": np.array([skeleton.bones[h]["name"] for h in order]),
        "parents": np.array(parents),
        "rest_world": rest_world,
        "world": frames,
        "fps": fps,
        "animated": len(channels),
    }


def export_motions(loader: AssetLoader, parts: list[str], clip_paths: list[str], out_dir: Path):
    skeleton = Skeleton()
    for part in parts:
        skeleton.add_part(loader, part)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for clip_path in clip_paths:
        clip = next(o for o in loader.objects_at(clip_path, "AnimationClip"))
        tree = clip.tree()
        data = sample_clip(tree, skeleton)
        name = tree["m_Name"].split("@")[-1]
        target = out_dir / f"{name}.npz"
        np.savez_compressed(target, name=name, **data)
        written.append((name, len(data["world"]), data["animated"]))
    return written
