"""Export character parts (meshes, skeleton, skin weights, textures) to a .glb file for Blender.

Unity is left-handed (X right, Y up, Z forward); glTF is right-handed. Positions
and directions are converted by negating X, quaternions by negating Y and Z,
matrices by S*M*S with S = diag(-1, 1, 1, 1), and triangle winding is reversed.
Every mesh keeps its source identifiers in glTF "extras" so edits can be mapped
back onto the original asset.
"""

from __future__ import annotations

import io
import json
import math
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ap_modding.assets import AssetLoader, Obj

S4 = np.diag([-1.0, 1.0, 1.0, 1.0])
BASE_COLOR_SLOTS = ("_BaseMap", "_MainTex", "_BaseColorMap", "_DiffuseMap", "_Albedo")


def signed32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - (1 << 32) if value >= 1 << 31 else value


def euler_to_quat(x: float, y: float, z: float) -> np.ndarray:
    """Unity Quaternion.Euler: rotate around Z, then X, then Y. Returns (x, y, z, w)."""

    def axis(ax, deg):
        h = math.radians(deg) / 2
        q = np.zeros(4)
        q[ax] = math.sin(h)
        q[3] = math.cos(h)
        return q

    def mul(a, b):
        ax, ay, az, aw = a
        bx, by, bz, bw = b
        return np.array(
            [
                aw * bx + ax * bw + ay * bz - az * by,
                aw * by - ax * bz + ay * bw + az * bx,
                aw * bz + ax * by - ay * bx + az * bw,
                aw * bw - ax * bx - ay * by - az * bz,
            ]
        )

    return mul(mul(axis(1, y), axis(0, x)), axis(2, z))


def quat_matrix(q: np.ndarray) -> np.ndarray:
    x, y, z, w = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


@dataclass
class Bone:
    name: str
    hash: int
    parent: int
    pos: np.ndarray
    rot: np.ndarray  # quaternion, Unity space
    scale: np.ndarray

    def local_matrix(self) -> np.ndarray:
        m = np.eye(4)
        m[:3, :3] = quat_matrix(self.rot) * self.scale
        m[:3, 3] = self.pos
        return m


@dataclass
class GltfBuilder:
    nodes: list = field(default_factory=list)
    meshes: list = field(default_factory=list)
    skins: list = field(default_factory=list)
    materials: list = field(default_factory=list)
    textures: list = field(default_factory=list)
    images: list = field(default_factory=list)
    accessors: list = field(default_factory=list)
    views: list = field(default_factory=list)
    blob: bytearray = field(default_factory=bytearray)

    def view(self, data: bytes, target: int | None = None) -> int:
        while len(self.blob) % 4:
            self.blob.append(0)
        entry = {"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(data)}
        if target:
            entry["target"] = target
        self.blob += data
        self.views.append(entry)
        return len(self.views) - 1

    def accessor(
        self, array: np.ndarray, kind: str, component: int, target=None, bounds=False
    ) -> int:
        view = self.view(np.ascontiguousarray(array).tobytes(), target)
        entry = {"bufferView": view, "componentType": component, "count": len(array), "type": kind}
        if bounds:
            entry["min"] = array.min(axis=0).tolist()
            entry["max"] = array.max(axis=0).tolist()
        self.accessors.append(entry)
        return len(self.accessors) - 1

    def write_glb(self, path: Path, scene_nodes: list[int], extras: dict) -> None:
        doc = {
            "asset": {"version": "2.0", "generator": "ap-modding export_gltf", "extras": extras},
            "scene": 0,
            "scenes": [{"nodes": scene_nodes}],
            "nodes": self.nodes,
            "meshes": self.meshes,
            "skins": self.skins,
            "materials": self.materials,
            "textures": self.textures,
            "images": self.images,
            "samplers": [{"magFilter": 9729, "minFilter": 9987}],
            "accessors": self.accessors,
            "bufferViews": self.views,
            "buffers": [{"byteLength": len(self.blob)}],
        }
        doc = {k: v for k, v in doc.items() if v != []}
        js = json.dumps(doc, separators=(",", ":")).encode()
        js += b" " * (-len(js) % 4)
        blob = bytes(self.blob) + b"\0" * (-len(self.blob) % 4)
        out = struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(blob))
        out += struct.pack("<II", len(js), 0x4E4F534A) + js
        out += struct.pack("<II", len(blob), 0x004E4942) + blob
        path.write_bytes(out)


class CharacterExporter:
    def __init__(self, loader: AssetLoader):
        self.loader = loader
        self.gltf = GltfBuilder()
        self.bones: dict[int, Bone] = {}
        self.bone_node: dict[int, int] = {}
        self.texture_cache: dict[tuple, int] = {}
        self.report: list[str] = []

    # ---- skeleton -------------------------------------------------------
    def add_bones(self, bone_list: list[dict]) -> None:
        for b in bone_list:
            h = b["boneHash"]
            if h in self.bones:
                continue
            e = b["localEulerAngles"]
            self.bones[h] = Bone(
                b["boneName"],
                h,
                b["parentHash"],
                np.array([b["localPosition"][k] for k in "xyz"]),
                euler_to_quat(e["x"], e["y"], e["z"]),
                np.array([b["localScale"][k] for k in "xyz"]),
            )

    def synthetic_bone(self, path_hash: int, bind_pose: np.ndarray) -> int:
        """A skin bone missing from the part data: rebuild it from its bind pose under the root."""
        if path_hash in self.bone_node:
            return self.bone_node[path_hash]
        root = next(h for h, b in self.bones.items() if b.parent not in self.bones)
        local = np.linalg.inv(self.world(root)) @ np.linalg.inv(bind_pose)
        node = {
            "name": f"unknown_{path_hash:08x}",
            "matrix": (S4 @ local @ S4).T.reshape(-1).tolist(),
            "extras": {"ap_bone_path_hash": path_hash, "ap_synthetic": True},
        }
        self.gltf.nodes.append(node)
        index = len(self.gltf.nodes) - 1
        self.gltf.nodes[self.bone_node[root]].setdefault("children", []).append(index)
        self.bone_node[path_hash] = index
        self.report.append(f"warning: skin bone {path_hash:08x} not in part data; rebuilt")
        return index

    def bone_path(self, h: int) -> str:
        names = []
        while h in self.bones:
            names.append(self.bones[h].name)
            h = self.bones[h].parent
        return "/".join(reversed(names))

    def world(self, h: int) -> np.ndarray:
        bone = self.bones[h]
        local = bone.local_matrix()
        if bone.parent in self.bones:
            return self.world(bone.parent) @ local
        return local

    def build_skeleton(self) -> list[int]:
        for h, bone in self.bones.items():
            q = bone.rot
            node = {
                "name": bone.name,
                "translation": [-bone.pos[0], bone.pos[1], bone.pos[2]],
                "rotation": [q[0], -q[1], -q[2], q[3]],
                "scale": bone.scale.tolist(),
                "extras": {"ap_bone_hash": h},
            }
            self.gltf.nodes.append(node)
            self.bone_node[h] = len(self.gltf.nodes) - 1
        roots = []
        for h, bone in self.bones.items():
            if bone.parent in self.bone_node:
                self.gltf.nodes[self.bone_node[bone.parent]].setdefault("children", []).append(
                    self.bone_node[h]
                )
            else:
                roots.append(self.bone_node[h])
        return roots

    # ---- materials ------------------------------------------------------
    def texture(self, owner: Obj, pptr: dict) -> int | None:
        tex = self.loader.resolve(owner, pptr)
        if tex is None:
            return None
        key = (tex.sfile.name, tex.reader.path_id)
        if key not in self.texture_cache:
            data = tex.read()
            buf = io.BytesIO()
            data.image.save(buf, format="PNG")
            view = self.gltf.view(buf.getvalue())
            self.gltf.images.append(
                {"name": data.m_Name, "mimeType": "image/png", "bufferView": view}
            )
            self.gltf.textures.append({"source": len(self.gltf.images) - 1, "sampler": 0})
            self.texture_cache[key] = len(self.gltf.textures) - 1
        return self.texture_cache[key]

    def material(self, owner: Obj, pptr: dict) -> int:
        mat = self.loader.resolve(owner, pptr)
        if mat is None:
            self.gltf.materials.append({"name": "missing"})
            return len(self.gltf.materials) - 1
        tree = mat.tree()
        entry = {"name": tree["m_Name"], "pbrMetallicRoughness": {"metallicFactor": 0.0}}
        envs = dict(tree["m_SavedProperties"]["m_TexEnvs"])
        slot = next(
            (s for s in BASE_COLOR_SLOTS if s in envs and envs[s]["m_Texture"]["m_PathID"]), None
        )
        if slot is None:  # fall back to the first texture whose name marks it as diffuse
            for name, env in envs.items():
                ref = self.loader.resolve(mat, env["m_Texture"])
                if ref is not None and "_d_" in ref.tree().get("m_Name", "") + "_":
                    slot = name
                    break
        if slot:
            index = self.texture(mat, envs[slot]["m_Texture"])
            if index is not None:
                entry["pbrMetallicRoughness"]["baseColorTexture"] = {"index": index}
        entry["extras"] = {
            "ap_texture_slots": sorted(n for n, e in envs.items() if e["m_Texture"]["m_PathID"])
        }
        self.gltf.materials.append(entry)
        return len(self.gltf.materials) - 1

    # ---- meshes ---------------------------------------------------------
    def add_mesh(self, part_path: str, part: Obj, mesh_data: dict) -> int | None:
        from UnityPy.helpers.MeshHelper import MeshHandler

        mesh_obj = self.loader.resolve(part, mesh_data["mesh"])
        if mesh_obj is None:
            return None
        mesh = mesh_obj.read()
        handler = MeshHandler(mesh)
        handler.process()
        n = handler.m_VertexCount
        g = self.gltf

        pos = np.array(handler.m_Vertices, dtype=np.float32).reshape(n, 3)
        pos[:, 0] *= -1
        attrs = {"POSITION": g.accessor(pos, "VEC3", 5126, 34962, bounds=True)}
        if handler.m_Normals:
            nrm = np.array(handler.m_Normals, dtype=np.float32).reshape(n, 3)
            nrm[:, 0] *= -1
            lengths = np.linalg.norm(nrm, axis=1, keepdims=True)
            nrm = np.where(lengths > 0, nrm / np.maximum(lengths, 1e-12), [0, 1, 0]).astype(
                np.float32
            )
            attrs["NORMAL"] = g.accessor(nrm, "VEC3", 5126, 34962)
        if handler.m_UV0:
            uv = np.array(handler.m_UV0, dtype=np.float32).reshape(n, -1)[:, :2].copy()
            uv[:, 1] = 1.0 - uv[:, 1]
            attrs["TEXCOORD_0"] = g.accessor(uv, "VEC2", 5126, 34962)

        skin = None
        # Meshes name their bones by CRC32 of the full transform path ("Global/Hips/...").
        by_path = {zlib.crc32(self.bone_path(h).encode()): h for h in self.bones}
        bind = [
            np.array([[getattr(bp, f"e{r}{c}") for c in range(4)] for r in range(4)])
            for bp in mesh.m_BindPose
        ]
        joint_nodes, worst = [], 0.0
        for path_hash, m in zip(mesh.m_BoneNameHashes, bind, strict=True):
            h = by_path.get(path_hash)
            if h is not None:
                joint_nodes.append(self.bone_node[h])
                worst = max(worst, float(np.abs(np.linalg.inv(self.world(h)) - m).max()))
            else:
                joint_nodes.append(self.synthetic_bone(path_hash, m))
        if joint_nodes and handler.m_BoneWeights:
            joints = np.zeros((n, 4), dtype=np.uint16)
            weights = np.zeros((n, 4), dtype=np.float32)
            src_j = np.array(handler.m_BoneIndices, dtype=np.uint16).reshape(n, -1)[:, :4]
            src_w = np.array(handler.m_BoneWeights, dtype=np.float32).reshape(n, -1)[:, :4]
            joints[:, : src_j.shape[1]] = src_j
            weights[:, : src_w.shape[1]] = src_w
            sums = weights.sum(axis=1, keepdims=True)
            weights = np.where(sums > 0, weights / np.maximum(sums, 1e-12), [1, 0, 0, 0]).astype(
                np.float32
            )
            attrs["JOINTS_0"] = g.accessor(joints, "VEC4", 5123, 34962)
            attrs["WEIGHTS_0"] = g.accessor(weights, "VEC4", 5126, 34962)
            ibm = [(S4 @ m @ S4).T.reshape(-1) for m in bind]
            self.report.append(
                f"{mesh_data['meshName']}: bind pose vs part skeleton max diff {worst:.4f}"
            )
            ibm_acc = g.accessor(np.array(ibm, dtype=np.float32), "MAT4", 5126)
            g.skins.append({"joints": joint_nodes, "inverseBindMatrices": ibm_acc})
            skin = len(g.skins) - 1

        primitives = []
        materials = mesh_data.get("materials") or [mesh_data.get("material")]
        for i, tris in enumerate(handler.get_triangles()):
            if not tris:
                continue
            idx = np.array(tris, dtype=np.uint32)[:, [0, 2, 1]].reshape(-1)
            prim = {"attributes": attrs, "indices": g.accessor(idx, "SCALAR", 5125, 34963)}
            if i < len(materials) and materials[i]:
                prim["material"] = self.material(part, materials[i])
            primitives.append(prim)
        extras = {
            "ap_part": part_path,
            "ap_mesh_name": mesh_data["meshName"],
            "ap_mesh_cab": mesh_obj.sfile.name,
            "ap_mesh_path_id": mesh_obj.reader.path_id,
            "ap_vertex_count": n,
        }
        g.meshes.append({"name": mesh_data["meshName"], "primitives": primitives, "extras": extras})
        node = {
            "name": f"{Path(part_path).stem}:{mesh_data['meshName']}",
            "mesh": len(g.meshes) - 1,
            "extras": extras,
        }
        if skin is not None:
            node["skin"] = skin
        g.nodes.append(node)
        return len(g.nodes) - 1

    def export(self, part_paths: list[str], out: Path) -> list[str]:
        parts = []
        for path in part_paths:
            part = next(
                o for o in self.loader.objects_at(path, "MonoBehaviour") if "meshDatas" in o.tree()
            )
            tree = part.tree()
            parts.append((path, part, tree))
            for md in tree["meshDatas"]:
                self.add_bones(md["bones"])
        roots = self.build_skeleton()
        mesh_nodes = []
        for path, part, tree in parts:
            for md in tree["meshDatas"]:
                node = self.add_mesh(path, part, md)
                if node is not None:
                    mesh_nodes.append(node)
        self.gltf.write_glb(out, roots + mesh_nodes, {"ap_parts": part_paths})
        return self.report
