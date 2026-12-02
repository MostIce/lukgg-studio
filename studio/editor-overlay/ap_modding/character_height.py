"""Whole-character visual height, shared by the editor and the asset builder.

Height is the neutral model's vertical mesh span in client units, including its
outfit and headgear. It is not a lore height or an age control. A uniform visual
model scale preserves proportions and keeps animations and attachments together.
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path

from ap_modding.proportions import (
    normalized_proportions, neutral_proportions, original_model, model_bounds,
    apply_part_scales, apply_prefab_scales, apply_animations,
)


@lru_cache(maxsize=1)
def height_catalog() -> dict:
    data=json.loads((Path(__file__).parent / 'data/character_heights.json').read_text('utf-8'))
    try:
        extra=json.loads((Path(__file__).resolve().parents[2]/'workspace/launcher/height-models.json').read_text('utf-8'))
        from ap_modding.installation import GameInstall
        from ap_modding.studio_baseline import baseline
        if extra.get('game')==baseline(GameInstall.discover()):
            known={(r['id'],r['skin'])for r in data['models']}
            data['models'] += [r for r in extra['models']if(r['id'],r['skin'])not in known]
    except(OSError,ValueError,KeyError):pass
    return data


def height_limits() -> tuple[float, float]:
    data = height_catalog()
    return float(data["minimum"]["height"]), float(data["maximum"]["height"])


def character_entry(character_id: str, skin: str) -> dict:
    return next(
        row for row in height_catalog()["models"]
        if row["id"] == str(character_id) and row["skin"] == skin
    )


def resolve_editor_model(parts, *, character_id="", skin="", hints=()) -> dict:
    skins = set(re.findall(r"\d{2}_cloth_\d{3}", " ".join(parts)))
    rows = [r for r in height_catalog()["models"] if r["skin"] in skins]
    if skin:
        rows = [r for r in rows if r["skin"] == skin]
    if character_id:
        rows = [r for r in rows if r["id"] == str(character_id)]
    if len(rows) == 1:
        return rows[0]
    for hint in hints:
        # Both the original library path and its motions folder carry the ID.
        hint_parts = str(hint).replace("\\", "/").lower().split("/")
        matches = [r for r in rows if r["folder"].lower() in hint_parts
                   or r["id"] in hint_parts
                   or any(f"({r['id']})" in p for p in hint_parts)]
        if len(matches) == 1:
            return matches[0]
    raise ValueError("Open this character from its launcher page to identify its height model")


def validate_height(mod: dict) -> dict | None:
    spec = mod.get("character_height")
    if spec is None:
        return None  # existing edits remain compatible
    if not isinstance(spec, dict) or spec.get("version") not in (1, 2):
        raise ValueError("unsupported character_height version")
    try:
        row = character_entry(str(spec["character_id"]), str(spec["skin"]))
        height, native = float(spec["height"]), float(spec["source_height"])
    except (KeyError, StopIteration, TypeError, ValueError) as exc:
        raise ValueError("character_height does not identify a measured playable model") from exc
    lo, hi = height_limits()
    if not math.isfinite(height) or not lo - 1e-6 <= height <= hi + 1e-6:
        raise ValueError(f"height must be within the playable model range {lo:.6f}..{hi:.6f}")
    if not math.isfinite(native) or abs(native - row["height"]) > 1e-6:
        raise ValueError("height source measurement does not match this character/outfit")
    if not any(re.search(r'_'+re.escape(row['skin'])+r'_(?:lod[0-5]|extra|extramobile)\.asset$',p) for p in mod.get('parts',[])):
        raise ValueError("height character/outfit does not match the edit's parts")
    scale = min(hi, max(lo, height)) / native
    if "scale" in spec and abs(float(spec["scale"]) - scale) > 1e-6:
        raise ValueError("height scale and requested height disagree")
    proportions = normalized_proportions(spec.get("proportions"))
    if spec.get('prefab') and spec['prefab']!=row.get('prefab'):
        raise ValueError('Height model prefab does not match its measured appearance')
    if row.get('prefab'):
        spec={**spec,'prefab':row['prefab'],'animation_ids':row['animation_ids']}
    return {**spec, "character_id": row["id"], "body": row["body"], "proportions": proportions,
            "height": min(hi, max(lo, height)), "source_height": native, "scale": scale}


def share_height(builder, owners: dict, log=print) -> None:
    """A character's outfit mods share its prefab; never multiply a scale twice."""
    spec = validate_height(builder.mod)
    if spec is None or (abs(spec["scale"] - 1.0) < 1e-7 and neutral_proportions(spec["proportions"])):
        return
    cid = spec["character_id"]
    # The prefabs this edit adjusts: its exact prefab, or None for every variant of the character.
    mine = {spec["prefab"]} if spec.get("prefab") else None
    if cid in owners:
        owner, scale, proportions, done = owners[cid]
        if abs(spec["scale"] - scale) > 1e-6 or any(abs(spec["proportions"][k] - proportions[k]) > 1e-6 for k in proportions):
            raise ValueError(
                f"{builder.dir.name} and {owner} request different heights/proportions for character {cid}; "
                "select only one height/proportion setup for that character"
            )
        # 1.5: several slots of one character can be edited and used at once; a prefab already
        # adjusted is never scaled twice, and one not yet adjusted still gets its height.
        if done is None or (mine is not None and mine <= done):
            builder.skip_shared_character_height = True
        else:
            builder.skip_height_prefabs = set(done)
        owners[cid] = (owner, scale, proportions, None if mine is None or done is None else done | mine)
        log(f"  character {cid}: sharing height/proportions with {owner}")
    else:
        owners[cid] = (builder.dir.name, spec["scale"], spec["proportions"], mine)
    controls={k:v for k,v in spec['proportions'].items()if k not in ('body_width','body_depth')}
    builder.skip_animation_ids=set()
    if any(abs(v-1)>1e-7 for v in controls.values()):
        for animation in spec.get('animation_ids',[cid]):
            key=('animation',animation)
            if key in owners:
                owner,previous=owners[key]
                if any(abs(controls[k]-previous[k])>1e-6 for k in controls):
                    raise ValueError(f'{builder.dir.name} and {owner} request conflicting proportions for shared character animations')
                builder.skip_animation_ids.add(animation)
            else:owners[key]=(builder.dir.name,controls)


def _key(obj):
    return id(obj.sfile), obj.reader.path_id


def _resolve(loader, owner, pointer):
    if not pointer or not pointer.get("m_PathID"):
        return None
    return loader.resolve(owner, pointer)


def model_targets(loader, path: str) -> list[tuple]:
    """The visual-model parent belonging to this exact prefab container entry.

    Neither the entity's outer world transform nor animation-controlled Global
    bones are scaled. All root bones must agree on one intervening model parent.
    """
    objects = loader.objects_at(path)
    bundle = next(o for o in objects if o.type == "AssetBundle" and any(
        p.lower() == path.lower() for p, _ in o.tree().get("m_Container", [])
    ))
    entry = next(v for p, v in bundle.tree()["m_Container"] if p.lower() == path.lower())
    root = _resolve(loader, bundle, entry["asset"])
    if root is None or root.type != "GameObject":
        raise ValueError(f"{path}: prefab root is not a GameObject")
    components = [_resolve(loader, root, item["component"])
                  for item in root.tree()["m_Component"]]
    root_transform = next(o for o in components if o and o.type == "Transform")
    results = []
    for entity in objects:
        if entity is None or entity.type != "MonoBehaviour":
            continue
        data = entity.tree().get("data", {})
        entries = data.get("bone", {}).get("boneMap", {}).get("m_entries", [])
        roots = [b for b in entries if b.get("parentHash") == 0]
        if not roots:
            continue
        entity_go = _resolve(loader, entity, entity.tree()["m_GameObject"])
        attached = [_resolve(loader, entity_go, item["component"])
                    for item in entity_go.tree()["m_Component"]]
        ancestor = next(o for o in attached if o and o.type == "Transform")
        ancestry = set()
        while ancestor is not None:
            key = _key(ancestor)
            if key in ancestry:
                raise ValueError(f"{path}: cyclic prefab transform hierarchy")
            ancestry.add(key)
            ancestor = _resolve(loader, ancestor, ancestor.tree()["m_Father"])
        if _key(root_transform) not in ancestry:
            continue  # another prefab can be serialized in the same bundle
        parents = {}
        for bone in roots:
            transform = _resolve(loader, entity, bone["transform"])
            parent = _resolve(loader, transform, transform.tree()["m_Father"])
            if parent is None or parent.type != "Transform":
                raise ValueError(f"{path}: root bone has no visual-model parent")
            parents[_key(parent)] = parent
        if len(parents) != 1:
            raise ValueError(f"{path}: root bones do not share one visual-model parent")
        model = next(iter(parents.values()))
        parent = _resolve(loader, model, model.tree()["m_Father"])
        if _key(model) == _key(root_transform) or parent is None or _key(parent) != _key(root_transform):
            raise ValueError(f"{path}: cannot isolate visual scale from the entity world transform")
        results.append((model, entity, root_transform))
    if len(results) != 1:
        raise ValueError(f"{path}: expected one visual-model height target, found {len(results)}")
    return results


def apply_height(builder) -> None:
    spec = validate_height(builder.mod)
    if spec is None or (abs(spec["scale"] - 1.0) < 1e-7 and neutral_proportions(spec["proportions"])):
        return
    loader = builder.loader
    values = spec["proportions"]
    model_scale, floor_offset, factors, model = spec["scale"], 0.0, {}, None
    source_floor = character_entry(spec["character_id"], spec["skin"])["floor"]
    if spec["version"] == 2:
        floor_offset = source_floor * (1 - model_scale)
    if any(abs(v - 1.0) > 1e-7 for k, v in values.items() if k not in ("body_width", "body_depth")):
        model = original_model(loader, builder.mod["parts"])
        low, high, factors = model_bounds(model, values)
        span = float(high[1] - low[1])
        model_scale = spec["height"] / span
        floor_offset = source_floor - model_scale * float(low[1])
        if "proportioned_height" in spec and abs(float(spec["proportioned_height"]) - span) > 0.003:
            raise ValueError("Editor and game rig disagree on proportioned height; this edit needs inspection")
        changed = apply_part_scales(builder, factors)
        builder.report.notes.append(f"proportions: {len(factors)} compensated bone scales in {changed} part assets")
    if getattr(builder, "skip_shared_character_height", False):
        return  # per-outfit bone data still gets adjusted; shared prefab/animations only once
    visual_scale = (model_scale * values["body_width"], model_scale, model_scale * values["body_depth"])
    prefix = f"pre_1_{spec['body']}_{spec['character_id']}"
    pattern = re.compile(r"/" + re.escape(prefix) + r"(?:_[a-zA-Z0-9]+)*\.prefab$")
    paths = [spec['prefab']]if spec.get('prefab')else sorted(set(p for p in loader.catalog.search(
        f"Assets/ResourcesAssets/Character/Prefab/%{prefix}%.prefab", 500
    ) if pattern.search(p)))
    if not paths:
        raise ValueError(f"character {spec['character_id']}: no model prefab to apply height")
    paths = [p for p in paths if p not in getattr(builder, "skip_height_prefabs", ())]  # adjusted by another edit
    # Resolve all variants first, so an incompatible variant fails before any mutation.
    targets = [(path, target) for path in paths for target in model_targets(loader, path)]
    seen = set()
    for path, (model, entity, _) in targets:
        if _key(model) in seen:
            continue
        seen.add(_key(model))
        original = model.tree()["m_LocalScale"]
        builder.tree(model)["m_LocalScale"] = {axis: float(original[axis]) * factor
                                                for axis, factor in zip("xyz", visual_scale)}
        if abs(floor_offset) > 1e-9:
            builder.tree(model)["m_LocalPosition"]["y"] += floor_offset
        if factors:
            apply_prefab_scales(builder, entity, factors)
        # Rendering/height metadata follows the visual scale; world/collision roots stay original.
        if "halfHeight" in entity.tree()["data"]:
            builder.tree(entity)["data"]["halfHeight"] = float(entity.tree()["data"]["halfHeight"]) * spec["scale"]
        builder.report.notes.append(
            f"height {spec['height']:.6f}, visual scale {tuple(round(v, 6) for v in visual_scale)} -> {path.rsplit('/', 1)[-1]}"
        )
    if factors:
        # The game animates these scale channels; changing only rest bones gets overwritten.
        rig = original_model(loader, builder.mod["parts"])
        changed=0
        ids=[cid for cid in spec.get('animation_ids',[spec['character_id']]) if cid not in getattr(builder,'skip_animation_ids',())]
        # Parallel clip bundles are reconciled within one call only: with several animation IDs a
        # bundle could hold clips scaled by different calls, so those builds stay sequential.
        builder.single_animation_pass=len(ids)==1
        for cid in ids:
            protected=getattr(loader,'_proportion_protected_refs',set())
            protected.update(loader.ref_of(obj.sfile)for obj,_ in builder.trees.values())
            loader._proportion_protected_refs=protected
            changed+=apply_animations(builder,cid,rig[3],factors)
        builder.report.notes.append(f"proportions retained in {changed} character animation clips")
