"""Neutral whole-body proportions shared by Blender and the game asset builder.

Region sizes are absolute relative to the original rig. Child regions compensate
for their parent's scale, so changing torso size does not also enlarge the head,
arms or hands. Height normalization is applied after these adjustments.
"""
from __future__ import annotations

import math
import re
import struct
import zlib

import numpy as np

TRANSFORM = 4
DIMS = {1: 3, 2: 4, 3: 3, 4: 3}

PROPORTIONS = {
    "body_width": ("Overall width", 0.70, 1.30, "Overall side-to-side build"),
    "body_depth": ("Overall depth", 0.70, 1.30, "Overall front-to-back build"),
    "head_size": ("Head size", 0.75, 1.25, "Head, face and attached hair/accessories together"),
    "head_width": ("Head width", 0.85, 1.15, "Side-to-side head width on top of Head size; face, hair and accessories follow"),
    "head_depth": ("Head depth", 0.85, 1.15, "Front-to-back head depth on top of Head size; face, hair and accessories follow"),
    "torso_size": ("Torso size", 0.85, 1.15, "Torso size; head and limb size remain independent"),
    "neck_size": ("Neck size", 0.85, 1.15, "Neck size and length; head size remains independent"),
    "arm_size": ("Arms: size / reach", 0.80, 1.20, "Arm length and build; hand size remains independent"),
    "upper_arm_size": ("Upper-arm proportion", .85, 1.15, "Upper-arm size relative to the arm setting; forearms stay independent"),
    "forearm_size": ("Forearm proportion", .85, 1.15, "Forearm size relative to the arm setting; hands stay independent"),
    "leg_size": ("Legs: size / reach", 0.80, 1.20, "Leg length and build; foot size remains independent"),
    "upper_leg_size": ("Upper-leg proportion", .85, 1.15, "Upper-leg size relative to the leg setting; lower legs stay independent"),
    "lower_leg_size": ("Lower-leg proportion", .85, 1.15, "Lower-leg size relative to the leg setting; feet stay independent"),
    "hand_size": ("Hand size", 0.75, 1.25, "Hand and finger size independently of arm size"),
    "foot_size": ("Foot size", 0.75, 1.25, "Foot and toe size independently of leg size"),
}


def normalized_proportions(values=None):
    if values is None:
        values = {}
    if not isinstance(values, dict) or set(values) - set(PROPORTIONS):
        raise ValueError("unknown character proportion controls")
    result = {}
    for key, (_, lo, hi, _) in PROPORTIONS.items():
        value = float(values.get(key, 1.0))
        if not math.isfinite(value) or not lo - 1e-6 <= value <= hi + 1e-6:
            raise ValueError(f"{key} must be between {lo} and {hi}")
        result[key] = min(hi, max(lo, value))
    return result


def neutral_proportions(values):
    return all(abs(v - 1.0) < 1e-7 for v in values.values())


# Controls added after 1.5. An edit or preset exports them only when they differ from 1, so
# unchanged edits keep exactly the manifest (and build inputs) they had before.
OPTIONAL = ("head_width", "head_depth")
# Model-space directions the Head's width and depth follow, per coordinate convention: the
# game (Unity: x across, y up, z forward) and the Blender editor (x across, z up, -y forward).
AXES = {"game": ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0)), "blender": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))}
MIN_ALIGNMENT = 0.85  # cosine between a Head bone axis and the anatomical direction it scales


def exported_proportions(values):
    """The proportion values an edit or preset writes: the optional controls only when used."""
    values = normalized_proportions(values)
    return {k: v for k, v in values.items() if k not in OPTIONAL or abs(v - 1.0) > 1e-7}


def head_axes(world, convention="game"):
    """Indices of the Head bone's local axes that run across (width) and front-to-back
    (depth), checked against the anatomical directions. Refuses a rig whose head axes are
    not clearly aligned with them: a non-uniform scale on a skewed axis would distort the face."""
    rot = np.asarray(world, dtype=float)[:3, :3]
    cols = rot / np.maximum(np.linalg.norm(rot, axis=0, keepdims=True), 1e-12)
    lateral, forward = (np.asarray(v) for v in AXES[convention])
    across = np.abs(lateral @ cols)
    depth = np.abs(forward @ cols)
    i, j = int(np.argmax(across)), int(np.argmax(depth))
    if i == j or across[i] < MIN_ALIGNMENT or depth[j] < MIN_ALIGNMENT:
        raise ValueError("Head width/depth: this rig's head bone is not aligned with the face; "
                         "use Head size instead")
    return i, j


def factor_vector(factor):
    """A bone scale factor as three per-axis values (a plain float scales uniformly)."""
    if isinstance(factor, (tuple, list, np.ndarray)):
        return tuple(float(f) for f in factor)
    return (float(factor),) * 3


def relative_scales(parents: dict[str, str | None], values, worlds=None, convention="game") -> dict:
    """Per-bone scale factors relative to the parent's. A factor is a float (uniform), or a
    (x, y, z) tuple in the bone's own axes for the Head when Head width/depth are used (they
    need the rest `worlds` to find the head's anatomical axes)."""
    values = normalized_proportions(values)
    torso = next((name for name in ("LowerBack", "Spine", "Spine1") if name in parents), None)
    anchors = {}
    for control, names in (
        ("torso_size", (torso,) if torso else ()),
        ("neck_size", ("Neck",)), ("head_size", ("Head",)),
        ("arm_size", ("LeftArm", "RightArm")), ("leg_size", ("LeftUpLeg", "RightUpLeg")),
        ("hand_size", ("LeftHand", "RightHand")), ("foot_size", ("LeftFoot", "RightFoot")),
    ):
        for name in names:
            if name in parents:
                anchors[name] = values[control]
            elif abs(values[control] - 1) > 1e-7:
                raise ValueError(f"{control}: this rig has no {name} bone")
        if not names and abs(values[control] - 1) > 1e-7:
            raise ValueError(f"{control}: this rig has no torso bone")
    for control, overall, names in (
        ("upper_arm_size", "arm_size", ("LeftArm", "RightArm")),
        ("forearm_size", "arm_size", ("LeftForeArm", "RightForeArm")),
        ("upper_leg_size", "leg_size", ("LeftUpLeg", "RightUpLeg")),
        ("lower_leg_size", "leg_size", ("LeftLeg", "RightLeg")),
    ):
        for name in names:
            if name in parents:
                anchors[name] = values[overall] * values[control]
            elif abs(values[control] - 1) > 1e-7:
                raise ValueError(f"{control}: this rig has no {name} bone")
    factors = {}
    for name, wanted in anchors.items():
        parent = parents.get(name)
        visited = {name}
        while parent is not None and parent not in anchors:
            if parent in visited:
                raise ValueError("cyclic rig hierarchy")
            visited.add(parent)
            parent = parents.get(parent)
        inherited = anchors.get(parent, 1.0)
        multiplier = wanted / inherited
        if abs(multiplier - 1) > 1e-7:
            factors[name] = multiplier
    if any(abs(values[k] - 1.0) > 1e-7 for k in OPTIONAL):
        if "Head" not in parents:
            raise ValueError("head_width: this rig has no Head bone")
        if worlds is None or "Head" not in worlds:
            raise ValueError("Head width/depth need the rig's rest pose")
        across, depth = head_axes(worlds["Head"], convention)
        vector = [float(factors.get("Head", 1.0))] * 3
        vector[across] *= values["head_width"]
        vector[depth] *= values["head_depth"]
        # (the Head's children are not anchors: face, hair and accessories follow the head)
        factors["Head"] = tuple(vector)
    return factors


def scaled_worlds(worlds, parents, factors):
    """Rest-world matrices after the relative uniform bone scales."""
    out = {}
    visiting = set()
    def visit(name):
        if name in out:
            return out[name]
        if name in visiting:
            raise ValueError("cyclic rig hierarchy")
        visiting.add(name)
        parent = parents.get(name)
        local = np.linalg.inv(worlds[parent]) @ worlds[name] if parent in worlds else worlds[name].copy()
        factor = factors.get(name, 1.0)
        if isinstance(factor, tuple):  # per axis, in the bone's own frame (its columns)
            local[:3, :3] *= np.asarray(factor)[None, :]
        else:
            local[:3, :3] *= factor
        out[name] = visit(parent) @ local if parent in worlds else local
        visiting.remove(name)
        return out[name]
    for name in worlds:
        visit(name)
    return out


def deform_points(points, names, slots, weights, transforms):
    """Linear skinning in model space, with unchanged influences retained exactly."""
    points = np.asarray(points, dtype=np.float64)
    slots, weights = np.asarray(slots, dtype=np.int64), np.asarray(weights, dtype=np.float64)
    transforms = np.array([transforms.get(n, np.eye(4)) for n in names] + [np.eye(4)])
    safe = np.where((slots >= 0) & (slots < len(names)), slots, len(names))
    total = np.zeros_like(points)
    sums = weights.sum(axis=1)
    for k in range(slots.shape[1]):
        matrices = transforms[safe[:, k]]
        moved = np.einsum("nij,nj->ni", matrices[:, :3, :3], points) + matrices[:, :3, 3]
        total += weights[:, k, None] * moved
    nz = sums > 1e-9
    total[nz] /= sums[nz, None]
    total[~nz] = points[~nz]
    return total


def _asset(loader, path, kind, required=True):
    objects = loader.objects_at(path)
    for bundle in objects:
        if bundle.type != "AssetBundle":
            continue
        for name, item in bundle.tree().get("m_Container", []):
            if name.lower() == path.lower():
                obj = loader.resolve(bundle, item["asset"])
                if obj and obj.type == kind:
                    obj.external = bool(item["asset"].get("m_FileID"))  # reached through the CAB table
                    return obj
    if required:
        raise ValueError(f"{path}: missing {kind} asset")
    return None  # catalog can also name uninstalled language/cinematic dependencies


def listed(loader, path):
    """Whether an AssetBundle container in the clip's lookup route names this path."""
    for bundle in loader.objects_at(path):
        if bundle.type == "AssetBundle" and any(name.lower() == path.lower() for name, _ in bundle.tree().get("m_Container", [])):
            return True
    return False


def original_model(loader, parts, binding_records=None):
    """Original skeleton and vertices; independent of body-shape edits being built."""
    from ap_modding.modbuild import ModBuilder, VertexLayout, POSITION, WEIGHT, INDEX
    by_hash, meshes, pending = {}, [], []
    for path in sorted(set(parts)):
        part = _asset(loader, path, "MonoBehaviour")
        for md in part.tree().get("meshDatas", []):
            for bone in md["bones"]:
                by_hash.setdefault(bone["boneHash"], bone)
            pending.append((path, part, md))
    names_by_path = {zlib.crc32(ModBuilder.bone_path(list(by_hash.values()), h).encode()): b["boneName"] for h, b in by_hash.items()}
    for path, part, md in pending:
            obj = loader.resolve(part, md["mesh"])
            if obj is None:
                continue
            tree = obj.tree()
            layout = VertexLayout(tree["m_VertexData"])
            buf = bytearray(tree["m_VertexData"]["m_DataSize"])
            points = layout.view(buf, POSITION, np.float32)[:, :3].astype(np.float64).copy()
            if layout.has(INDEX):
                slots = layout.view(buf, INDEX).astype(np.int64).copy()
                weights = layout.weights(buf) if layout.has(WEIGHT) else np.ones(slots.shape)
                names = [names_by_path.get(h, f"__unmapped_{h}") for h in tree["m_BoneNameHashes"]]
                meshes.append((points, names, slots, weights))
                if binding_records is not None:
                    binding_records.append({"part": path, "mesh": md["meshName"], "names": names, "slots": slots, "weights": weights})
            else:
                meshes.append((points, [], np.zeros((len(points), 0), int), np.zeros((len(points), 0))))
    worlds_by_hash = ModBuilder.bone_world(list(by_hash.values()))
    worlds = {b["boneName"]: worlds_by_hash[h] for h, b in by_hash.items()}
    parents = {b["boneName"]: by_hash[b["parentHash"]]["boneName"] if b["parentHash"] in by_hash else None for b in by_hash.values()}
    paths = {zlib.crc32(ModBuilder.bone_path(list(by_hash.values()), h).encode()): b["boneName"] for h, b in by_hash.items()}
    return worlds, parents, meshes, paths


def model_bounds(model, values, convention="game"):
    worlds, parents, meshes, _ = model
    factors = relative_scales(parents, values, worlds, convention)
    new = scaled_worlds(worlds, parents, factors)
    transforms = {name: new[name] @ np.linalg.inv(worlds[name]) for name in worlds}
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for points, names, slots, weights in meshes:
        moved = deform_points(points, names, slots, weights, transforms) if names else points
        low, high = np.minimum(low, moved.min(axis=0)), np.maximum(high, moved.max(axis=0))
    if not np.isfinite([low, high]).all() or high[1] <= low[1]:
        raise ValueError("invalid proportioned model bounds")
    return low, high, factors


def scale_animation(tree, path_factors):
    """Multiply runtime scale curves, including streamed polynomial coefficients."""
    channels, index = {}, 0
    for binding in tree["m_ClipBindingConstant"]["genericBindings"]:
        dims = DIMS.get(binding["attribute"], 1) if binding["typeID"] == TRANSFORM else 1
        factor = factor_vector(path_factors.get(binding["path"], 1.0))
        if (binding["typeID"] == TRANSFORM and binding["attribute"] == 3
                and any(abs(f - 1) > 1e-7 for f in factor)):
            for k in range(3):
                channels[index + k] = factor[k]
        index += dims
    if not channels:
        return 0
    data = tree["m_MuscleClip"]["m_Clip"]["data"]
    streamed, dense, const = data["m_StreamedClip"], data["m_DenseClip"], data["m_ConstantClip"]
    ns, nd = streamed["curveCount"], dense["m_CurveCount"]
    raw = bytearray(np.asarray(streamed["data"], dtype=np.uint32).tobytes())
    pos = 0
    while pos < len(raw):
        if pos + 8 > len(raw):
            raise ValueError("truncated streamed animation header")
        _, count = struct.unpack_from("<fi", raw, pos)
        pos += 8
        if count < 0 or pos + count * 20 > len(raw):
            raise ValueError("invalid streamed animation key count")
        for _ in range(count):
            channel, *coefficients = struct.unpack_from("<i4f", raw, pos)
            if channel in channels:
                struct.pack_into("<4f", raw, pos + 4, *(c * channels[channel] for c in coefficients))
            pos += 20
    streamed["data"] = np.frombuffer(raw, dtype=np.uint32).tolist()
    for channel, factor in channels.items():
        if channel < ns:
            continue
        if channel < ns + nd:
            column = channel - ns
            for frame in range(dense["m_FrameCount"]):
                at = frame * nd + column
                dense["m_SampleArray"][at] *= factor
        else:
            const["data"][channel - ns - nd] *= factor
    return len(channels) // 3


def apply_part_scales(builder, factors):
    from ap_modding.modbuild import LOD_SUFFIXES,part_stem
    changed = 0
    for part_path in sorted(set(builder.mod["parts"])):
        stem = part_stem(part_path)
        for suffix in LOD_SUFFIXES:
            try:
                part = builder.part_object(f"{stem}_{suffix}.asset")
            except (KeyError, StopIteration):
                continue
            original = part.tree()
            if not any(b["boneName"] in factors for md in original["meshDatas"] for b in md["bones"]):
                continue
            tree = builder.tree(part)
            by = {b["boneHash"]: b for md in original["meshDatas"] for b in md["bones"]}
            for md in tree["meshDatas"]:
                for bone in md["bones"]:
                    if bone["boneName"] in factors:
                        base = by[bone["boneHash"]]["localScale"]
                        f = factor_vector(factors[bone["boneName"]])
                        bone["localScale"] = {a: float(base[a]) * f[i] for i, a in enumerate("xyz")}
            changed += 1
    return changed


def apply_prefab_scales(builder, entity, factors):
    entries = entity.tree()["data"]["bone"]["boneMap"]["m_entries"]
    for entry in entries:
        obj = builder.loader.resolve(entity, entry["transform"])
        go = builder.loader.resolve(obj, obj.tree()["m_GameObject"])
        factor = factors.get(go.tree()["m_Name"])
        if factor is not None:
            base = obj.tree()["m_LocalScale"]
            f = factor_vector(factor)
            builder.tree(obj)["m_LocalScale"] = {a: float(base[a]) * f[i] for i, a in enumerate("xyz")}


def merge_clip_results(results, seen, changed_refs):
    """Combine parallel clip results (clip_workers.run) with the sequential pass's rules.

    A worker's bundle holds exactly one scaled clip. It is used only when no other change touches
    that bundle; otherwise every scaled clip in the bundle is redone in-process, where all changes
    to it share one environment. `seen` (asset keys already handled) is updated in place.
    """
    prebuilt, owner, sequential, shared = {}, {}, [], set()
    remembered, unavailable, missing = [], 0, []
    for path, bindings, ref, asset_id, data, *_ in results:  # optional trailing worker statistics
        if bindings is None:
            unavailable += 1
            if asset_id == "unlisted":
                missing.append(path)
            continue
        asset_key = (ref, *asset_id)
        if asset_key in seen:
            continue
        seen.add(asset_key)
        stats = _[0] if _ else ()
        external = stats[6] if len(stats) > 6 else None
        remembered.append((path, set(bindings), ref, asset_id[0], external))
        if data is None:
            continue
        if ref in changed_refs or ref in shared or ref in prebuilt:
            if ref in prebuilt:
                first_path, first_key = owner.pop(ref)
                del prebuilt[ref]
                seen.discard(first_key)
                sequential.append(first_path)
            shared.add(ref)
            seen.discard(asset_key)
            sequential.append(path)
            continue
        prebuilt[ref] = data
        owner[ref] = (path, asset_key)
    return {"prebuilt": prebuilt, "sequential": sequential, "remembered": remembered, "unavailable": unavailable,
            "missing": missing}


def prebuilt_inputs(results, prebuilt):
    """(bundle -> SHA-256 of the original each chosen payload was built from, packs read).

    The digest comes from the result whose payload was chosen, never from another clip of the same
    bundle; if any clip pass saw different original bytes for a chosen bundle, the build stops."""
    digests, packs, observed = {}, set(), {}
    for result in results:
        stats = result[5] if len(result) > 5 and result[5] else ()
        if len(stats) > 5:
            packs.update(stats[5])
        if result[2] is not None and len(stats) > 4 and stats[4]:
            observed.setdefault(result[2], set()).add(stats[4])
            if result[4] is not None and prebuilt.get(result[2]) is result[4]:
                digests[result[2]] = stats[4]
    for ref, seen in observed.items():
        if ref in prebuilt and seen != {digests.get(ref)}:
            raise RuntimeError(f"Game resources changed during the build ({ref.pack}). Close the game and "
                               "official launcher, then prepare again.")
    return digests, packs


def apply_animations(builder, cid, path_names, factors):
    path_factors = {path: factors[name] for path, name in path_names.items() if name in factors}
    if not path_factors:
        return 0
    from ap_modding.animation_index import AnimationIndex

    controls = {"LowerBack", "Spine", "Spine1", "Neck", "Head",
                "LeftArm", "RightArm", "LeftForeArm", "RightForeArm",
                "LeftUpLeg", "RightUpLeg", "LeftLeg", "RightLeg",
                "LeftHand", "RightHand", "LeftFoot", "RightFoot"}
    anchors = {path for path, name in path_names.items() if name in controls} | set(path_factors)
    index = AnimationIndex(builder.loader, cid, anchors)
    all_signatures = {path: struct.pack("<II", path, 3) for path in anchors}
    rows = builder.loader.catalog.db.execute(
        "SELECT DISTINCT path FROM path WHERE path LIKE ? OR path LIKE ?",
        (f"Assets/Arts/Character/Animation/%/{cid}/%.anim", f"Assets/Arts/Character/Animation/%/{cid}_%/%.anim"),
    )
    pattern = re.compile(r"/" + re.escape(cid) + r"(?:_[^/]+)?/")
    seen=getattr(builder,'_proportioned_clip_keys',set())
    builder._proportioned_clip_keys=seen
    changed, unavailable = 0, 0
    changed_refs = {builder.loader.ref_of(o.sfile) for o, _ in builder.trees.values()}
    changed_refs |= getattr(builder.loader, "_proportion_protected_refs", set())
    previous = None
    candidates = [path for (path,) in rows if pattern.search(path)]
    report = getattr(builder, "progress", None)
    if report is not None:
        report(f"Checking {len(candidates)} character animation clips")
    work, indexed = [], {}
    for path in candidates:
        cached = index.lookup(path)
        if cached is not None and not cached.intersection(path_factors):
            continue
        if cached is not None:
            indexed[path] = cached  # route, CAB and resolved bundle proven unchanged: eligible for clip_cache
        work.append(path)
    context = getattr(builder, "clip_workers", None)
    parallel = (context and len(work) >= 32 and getattr(builder, "single_animation_pass", False)
                and not getattr(builder, "prebuilt_bundles", None))
    if parallel:
        # Independent per-edit build: read, scale and re-encrypt clips in parallel processes,
        # reusing earlier results for clips whose inputs are byte-identical (clip_cache).
        from ap_modding import clip_workers
        from ap_modding.clip_cache import ClipCache
        cache = None
        try:
            cache = ClipCache(builder.loader, cid, path_factors)
        except OSError:
            pass
        reused = {}
        if cache is not None:
            eligible = [path for path in work if path in indexed]
            from concurrent.futures import ThreadPoolExecutor  # file reads and SHA-256 release the GIL
            with ThreadPoolExecutor(8) as threads:
                for path, hit in zip(eligible, threads.map(lambda p: cache.lookup(p, index.resolved(p)), eligible)):
                    # The entry must name the CAB the index just proved, and the index (not the entry)
                    # supplies the bindings: they cover every anchor this build tracks.
                    if hit is not None and index.same_resolution(path, hit[3][0], hit[5][6]):
                        reused[path] = (hit[0], sorted(indexed[path]), *hit[2:])
                    elif hit is not None:
                        cache.hits -= 1
                        cache.misses += 1
        fresh = [path for path in work if path not in reused]
        if report is not None and fresh:
            report(f"Reading {len(fresh)} animation clips on {min(clip_workers.workers(), len(fresh))} processes")
        from concurrent.futures.process import BrokenProcessPool
        try:
            computed = clip_workers.run(context, fresh, path_factors, all_signatures) if fresh else []
        except BrokenProcessPool as error:  # pool infrastructure failed; clip-data errors still raise
            computed = None
            if report is not None:
                report(f"Parallel clip pass unavailable ({error}); continuing in-process")
        results = None
        if computed is not None:
            by_path = {result[0]: result for result in computed}
            results = [reused.get(path) or by_path[path] for path in work]  # the merge sees input order
            if report is not None:
                if computed:
                    report(clip_workers.summary(computed))
        if results is not None:
            merged = merge_clip_results(results, seen, changed_refs)
            for path in merged["missing"]:
                index.remember_missing(path)
            if cache is not None:
                for result in computed:
                    used = result[4] is not None and merged["prebuilt"].get(result[2]) is result[4]
                    needed = (result[4] is None and result[1] is not None and result[2] is not None
                              and bool(set(result[1]) & path_factors.keys()))  # only clips the index sends back to work
                    if used or needed:
                        cache.store(result)  # a used bundle, or "this clip needs no change"
                cache.finish()
                if report is not None:
                    report(cache.summary())
            for path, bindings, resolved, cab, external in merged["remembered"]:
                index.remember(path, bindings, resolved, cab, external)
            builder.__dict__.setdefault("prebuilt_bundles", {}).update(merged["prebuilt"])
            digests = builder.__dict__.setdefault("prebuilt_digests", {})
            packs = builder.__dict__.setdefault("prebuilt_packs", set())
            chosen, read = prebuilt_inputs(results, merged["prebuilt"])
            digests.update(chosen)
            packs.update(read)
            changed += len(merged["prebuilt"])
            unavailable += merged["unavailable"]
            work = merged["sequential"]
    for path in work:
        before_refs = set(builder.loader._bundles)
        clip = _asset(builder.loader, path, "AnimationClip", required=False)
        if clip is None:
            unavailable += 1
            if not listed(builder.loader, path):
                index.remember_missing(path)
            for unused in set(builder.loader._bundles) - before_refs - changed_refs:
                builder.loader._bundles.pop(unused, None)
            continue
        ref = builder.loader.ref_of(clip.sfile)
        for unused in set(builder.loader._bundles) - before_refs - changed_refs - {ref}:
            builder.loader._bundles.pop(unused, None)
        if previous is not None and previous != ref and previous not in changed_refs:
            # Thousands of cinematic mouth clips have no affected body-scale channels.
            # Keep edited environments, and release untouched scan-only environments.
            builder.loader._bundles.pop(previous, None)
        previous = ref
        asset_key = ref, clip.sfile.name, clip.reader.path_id
        if asset_key in seen:
            continue
        seen.add(asset_key)
        raw = clip.reader.get_raw_data()
        bindings = {path for path, signature in all_signatures.items() if signature in raw}
        index.remember(path, bindings, ref, clip.sfile.name, getattr(clip, "external", None))
        if not bindings.intersection(path_factors):
            continue
        tree = clip.tree()
        if scale_animation(tree, path_factors):
            key = id(clip.sfile), clip.reader.path_id
            builder.trees[key] = clip, tree
            changed_refs.add(ref)
            changed += 1
    index.save()
    # Packs this pass depended on, including index-skipped clips: the edit cache revalidates them.
    builder.__dict__.setdefault("prebuilt_packs", set()).update(index.packs())
    if report is not None:
        report(f"Animation clips: {index.hits} reused from the index, {index.scanned} read, {changed} adjusted")
    if index.hits:
        builder.report.notes.append(f"animation index reused for {index.hits} clips")
    if unavailable or index.missing_hits:
        builder.report.notes.append(f"animation scan: {unavailable + index.missing_hits} references have no installed clip asset")
    return changed
